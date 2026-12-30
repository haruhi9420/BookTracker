"""
BookTracker 主程式入口（Flask 本機伺服器 + 靜默排程抓取模式）
============================================================
執行方式：
  - 一般模式：直接執行 BookTracker.exe（啟動本機網頁介面並自動開啟瀏覽器）
  - 排程模式：BookTracker.exe --fetch-only（靜默抓取今日新書並寫入本機快取，供每日排程使用）
"""

from __future__ import annotations

import argparse
import base64
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import unicodedata
import urllib.parse
import urllib.request
import uuid
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

import requests
from flask import Flask, Response, jsonify, request, send_file, send_from_directory

from core.analytics import (
    GENRE_CATALOG,
    build_clean_share_zip,
    compute_collection_stats,
    compute_upcoming_releases,
    detect_volume_gaps,
    export_sheets_to_xlsx,
    find_similar_book_groups,
    find_similar_series_pairs,
    match_blacklist,
    match_vip_watch,
    set_lending_tag,
)
from core.barcode_scanner import HardwareBarcodeScanner, extract_barcode_digits
from core.calendar_ics import build_books_ics
from core.config import export_portable_rules, get_sanitized_config, load_config, save_config
from core.cover_resolver import (
    check_tw_cover_upgrade,
    evaluate_jp_monitor_schedule,
    is_jp_cover_url,
    resolve_missing_covers,
)
from core.cover_vault import (
    COVER_FAILURE_LEDGER_KEY,
    _build_cover_request_headers,
    build_local_cover_index,
    cover_key_for_book,
    extract_cover_url_from_page,
    get_local_cover_url,
    get_local_cover_url_from_index,
    get_vault_stats,
    migrate_local_cover,
    purge_scheduled_orphans_now,
    reconcile_orphan_covers,
    record_cover_failure,
    record_cover_success,
    resolve_local_cover_path,
    sanitize_melonbooks_cover_url,
    save_cover_bytes,
    save_cover_from_url,
    save_cover_from_url_detailed,
    save_cover_from_url_or_page,
    should_skip_cover_attempt,
    summarize_cover_failure_ledger,
)
from core.db.memory_index import get_memory_index
from core.db.migrations import CURRENT_SCHEMA_VERSION
from core.doujin import (
    _collect_sheet_doujin_index,
    build_creator_circle_index,
    build_creators_overview,
    build_doujin_catalog,
    classify_book_creators,
    clean_circle_name,
    detect_circle_new_releases,
    detect_commercial_title_affix_candidates,
    detect_doujin_title_affix_candidates,
    extract_product_id_from_url,
    filter_active_doujin_new_releases,
    find_linked_circles_for_book,
    is_commercial_imprint_name,
    is_doujin_novel_book,
    is_row_doujin_book,
    match_clean_title_to_circle_works,
    match_doujin_item,
    merge_doujin_circle_records,
    merge_doujin_works_cache,
    normalize_doujin_key,
    parse_melon_circle_profile_html,
    parse_melon_circle_works_html,
    sanitize_circle_entry,
    split_author_names,
    split_commercial_author_illustrator,
    strip_doujin_title_affixes,
    suggest_creator_circle_links,
)
from core.gas_client import GasClient, GasClientError
from core.logger import get_action_logger
from core.models import BookItem, deduplicate_books, is_placeholder_cover
from core.normalizer import (
    build_series_history_targets,
    classify_purchase_target,
    extract_row_structured_fields,
    format_loan_column,
    generate_record_id,
    get_row_series_name,
    is_final_volume_title,
    normalize_book_category_value,
    normalize_completed_flag,
    normalize_isbn,
    normalize_publisher,
    parse_book_note_tags,
    parse_book_title,
    resolve_series_alias,
    update_book_note_tags,
)
from core.notifier import dispatch_notification, dispatch_release_countdown_notification, play_scan_sound
from core.organizer import (
    annotate_new_books,
    apply_series_publisher_inference,
    build_series_publisher_map,
    build_sheet_index,
    check_submit_conflicts,
    enrich_single_book,
    prepare_legacy_migration,
    prepare_legacy_purchased_migration,
    reannotate_book_dicts,
)
from core.paths import get_app_root, get_bundle_root, get_data_dir, get_logs_dir
from core.photo_recognizer import get_lan_ipv4, recognize_book_photo
from core.scheduler import (
    AutoRefreshManager,
    get_windows_task_status,
    register_windows_task,
    remove_windows_task,
)
from core.job_manager import get_job_manager
from core.rules import RuleEngine
from core.rules.title import (
    BOOK_FLAG_FIELDS,
    is_signed_book_title,
    normalize_signed_flag,
    resolve_book_flag_updates,
)
from core.scraper_loader import get_doujin_scraper, load_doujin_scrapers, load_external_scrapers
from core.storage import LocalStorage
from core.sync_engine import LocalFirstSyncEngine, is_gas_v4_compatible, is_gas_version_exact_match
from core.tray import start_system_tray
from routes import register_blueprints
from routes.lookup import get_books_ext_search_relay

APP_VERSION = "5.0.15"
# 嚴格所需最新雲端 GAS 版號（獨立於 APP_VERSION：僅在 gas/Code.gs 實際有改動時才進版；
# 兩端各自維持最新代號即可安全放行，不強迫未改 Code.gs 時也要同版號重貼！）
REQUIRED_GAS_VERSION = "5.0.8"


def _parse_semver_tuple(ver_str: str) -> tuple:
    nums = [int(x) for x in re.findall(r"\d+", str(ver_str or ""))[:4]]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def create_app() -> Flask:
    web_dir = get_bundle_root() / "web"
    app = Flask(__name__, static_folder=str(web_dir), static_url_path="/static")
    storage = LocalStorage()
    logger = get_action_logger()

    def get_gas() -> GasClient:
        cfg = load_config()
        return GasClient(cfg.get("gas_url", ""), cfg.get("gas_token", ""))

    sync_engine = LocalFirstSyncEngine(
        storage=storage,
        gas_factory=get_gas,
        cfg_loader=load_config,
        logger=logger,
        expected_gas_version=REQUIRED_GAS_VERSION,
    )
    job_manager = get_job_manager()
    local_data_seq = [int(storage.get_kv("local_data_seq") or 0)]

    def _bump_local_data_seq() -> int:
        local_data_seq[0] += 1
        try:
            storage.set_kv("local_data_seq", local_data_seq[0])
        except Exception:
            pass
        return local_data_seq[0]

    # ==================== 規則 #11：擴表／新分頁啟動自動同步 ＋ 統一經由 CloudWriteGateway P3 通道排程 ====================
    def _run_collection_cloud_sync_now(reason: str = "auto", mark_schema: bool = False) -> Dict[str, Any]:
        gas = get_gas()
        if not gas.is_configured():
            return {"ok": False, "skipped": True, "reason": "not_configured"}
        known_ver = _get_known_cloud_gas_version(live_probe=True)
        if not is_gas_version_exact_match(known_ver, REQUIRED_GAS_VERSION):
            return {"ok": False, "skipped": True, "reason": "gas_version_mismatch", "cloud_version": known_ver}
        try:
            from core.db.repositories.collection_repo import CollectionRepository as _CRepoBoot
            from routes.collection import sync_all_collection_tables_to_cloud
            if mark_schema:
                st_cur = storage.get_kv("sheet_state") or {}
                cfg_now = load_config()
                _CRepoBoot().auto_sync_persons_from_library(st_cur, cfg_now.get("doujin_circles") or [])
            res = sync_all_collection_tables_to_cloud(sync_engine, logger=logger, reason=reason, flush_now=True)
            if mark_schema or res.get("ok"):
                storage.set_kv("collection_cloud_synced_schema_v", CURRENT_SCHEMA_VERSION)
            return res
        except Exception as exc:
            logger.warn("COLLECTION", "collection.auto_sync.warn", f"創作人與簽名背景自動同步暫緩（{reason}，已保留於寫入閘道佇列待重試）：{exc}")
            return {"ok": False, "error": str(exc)}

    def _schedule_collection_cloud_sync(reason: str = "mutation", delay_sec: float = 8.0) -> None:
        """v5.0.8：廢除獨立 threading.Timer 繞道，一律依異動原因將受影響分頁入列 CloudWriteGateway P3 通道！"""
        try:
            gas = get_gas()
            if not gas.is_configured():
                return
            from routes.collection import resolve_collection_tables_for_reason, sync_all_collection_tables_to_cloud
            tables = resolve_collection_tables_for_reason(reason)
            sync_all_collection_tables_to_cloud(
                sync_engine,
                logger=logger,
                tables=tables,
                reason=reason,
                flush_now=False,
                delay_sec=delay_sec,
            )
        except Exception as exc:
            logger.warn("COLLECTION", "collection.auto_sync.warn", f"創作人與簽名寫入閘道排程失敗（{reason}）：{exc}")

    def run_startup_schema_cloud_sync(force: bool = False) -> Dict[str, Any]:
        """規則 #11：凡經核准擴充資料表／新雲端分頁，第一次重啟程式後自動寫入雲端備份，免手動點按。"""
        synced_v = int(storage.get_kv("collection_cloud_synced_schema_v") or 0)
        hidden_v = int(storage.get_kv("hidden_tables_synced_v") or 0)
        target_hidden_v = 2  # v5.0.14：納入 decisions / series_relations / source_links / category_overrides ＋ rules_manifest
        need_col = force or synced_v < CURRENT_SCHEMA_VERSION
        need_hid = force or hidden_v < target_hidden_v
        if not need_col and not need_hid:
            return {"ok": True, "skipped": True, "reason": "already_synced_current_schema", "schema_version": synced_v, "hidden_tables_synced_v": hidden_v}
        res_col: Dict[str, Any] = {"ok": True}
        if need_col:
            res_col = _run_collection_cloud_sync_now(reason="startup_schema_upgrade", mark_schema=True)
        if need_hid:
            gas = get_gas()
            if gas.is_configured():
                known_ver = _get_known_cloud_gas_version(live_probe=True)
                if is_gas_version_exact_match(known_ver, REQUIRED_GAS_VERSION):
                    for extra_tbl in ("decisions", "series_relations", "source_links", "category_overrides"):
                        sync_engine.enqueue_hidden_table(extra_tbl, reason="startup_hidden_tables_sync", delay_sec=3.0)
                    sync_engine.enqueue_settings_backup(reason="startup_rules_manifest_sync", delay_sec=4.0)
                    ok_h, _err_h = sync_engine.flush_channel_now("hidden_table", wait_timeout=20.0)
                    if ok_h:
                        storage.set_kv("hidden_tables_synced_v", target_hidden_v)
        return res_col

    register_blueprints(
        app,
        {
            "logger": logger,
            "storage": storage,
            "get_gas": get_gas,
            "sync_engine": sync_engine,
            "job_manager": job_manager,
            "get_logs_dir": lambda: get_logs_dir(),
            "schedule_collection_sync": _schedule_collection_cloud_sync,
        },
    )

    # ==================== v4.3.2 / v5.0.14 方案 A：嚴格 GAS 版本一致安全閘門（涵蓋全系統雲端寫入端點） ====================
    _SHEET_MUTATING_PATHS = {
        "/api/books/submit",
        "/api/books/ext_quick_add",
        "/api/books/affix/settings",
        "/api/books/affix/commit_strip",
        "/api/books/category_override",
        "/api/books/custom_categories",
        "/api/books/series_cover",
        "/api/books/swap_creator_role",
        "/api/covers/override",
        "/api/covers/push_to_cloud",
        "/api/sheet/init",
        "/api/sheet/sort",
        "/api/sheet/refresh_fix",
        "/api/sheet/enrich_all",
        "/api/migration/creator_audit/commit",
        "/api/sheet/transfer",
        "/api/sheet/update_book",
        "/api/sheet/batch_update_books",
        "/api/sheet/move_wishlist",
        "/api/sheet/batch_move_wishlist",
        "/api/sheet/revert_purchased",
        "/api/sheet/delete_book",
        "/api/sheet/normalize_books",
        "/api/sheet/undo_restore",
        "/api/sheet/cloud_rollback/restore",
        "/api/sheet/protection",
        "/api/sheet/lend_book",
        "/api/sheet/sync_tracked",
        "/api/sheet/tracked/update",
        "/api/sheet/reset_purchased_media",
        "/api/sync/flush",
        "/api/sync/missing_resolve",
        "/api/barcode/commit_new",
        "/api/barcode/scan",
        "/api/doujin/import_orders",
        "/api/doujin/purge_cancelled",
        "/api/doujin/apply_store_audit",
        "/api/doujin/start_local_audit",
        "/api/doujin/circles/sync_sheet",
        "/api/beta/photo/confirm",
        "/api/config/cloud_backup",
        "/api/series/merge_dual",
        "/api/series/group",
        "/api/series/decide",
        "/api/series/decide/revoke",
        "/api/persons",
        "/api/persons/sync_from_library",
        "/api/persons/external_ids",
        "/api/persons/ignored",
        "/api/persons/merge",
        "/api/persons/split",
        "/api/signatures",
        "/api/signatures/convert_from_books",
        "/api/signatures/sync_cloud",
    }
    _SHEET_MUTATING_DELETE_PREFIXES = (
        "/api/series/group/",
        "/api/persons/",
        "/api/signatures/",
    )

    def _get_known_cloud_gas_version(live_probe: bool = False) -> str:
        state_obj = storage.get_kv("sheet_state") or {}
        ver = str(state_obj.get("version") or sync_engine._cloud_gas_version or "").strip()
        if ver or not live_probe:
            return ver
        gas = get_gas()
        if gas.is_configured() and hasattr(gas, "check_revision"):
            try:
                rev_info = gas.check_revision() or {}
                ver = str(rev_info.get("version") or "").strip()
                if ver:
                    sync_engine._cloud_gas_version = ver
                    state_obj["version"] = ver
                    storage.set_kv("sheet_state", state_obj)
            except Exception:
                pass
        return ver

    @app.before_request
    def _enforce_strict_gas_version_gate():
        is_mutating_del = (
            request.method == "DELETE"
            and any(request.path.startswith(pfx) for pfx in _SHEET_MUTATING_DELETE_PREFIXES)
        )
        if not is_mutating_del and (request.method != "POST" or request.path not in _SHEET_MUTATING_PATHS):
            return None
        # 唯讀預覽／測試模式不攔截
        body_peek = request.get_json(silent=True) or {}
        if request.path == "/api/sheet/reset_purchased_media" and body_peek.get("preview_only"):
            return None
        if request.path == "/api/doujin/purge_cancelled" and body_peek.get("check_only", True):
            return None
        if request.path == "/api/sync/missing_resolve" and str(body_peek.get("action") or "").lower() != "restore":
            return None
        if request.path == "/api/barcode/scan":
            cfg_b = load_config()
            sm = str(body_peek.get("scan_mode") or (cfg_b.get("barcode_scanner") or {}).get("scan_mode") or "confirm").lower()
            if sm in ("test", "confirm"):
                return None

        gas = get_gas()
        if not gas.is_configured():
            return None
        cloud_ver = _get_known_cloud_gas_version(live_probe=True)
        if not cloud_ver:
            return None
        if not is_gas_version_exact_match(cloud_ver, REQUIRED_GAS_VERSION):
            msg = (
                f"⛔ 偵測到 Google Apps Script 版本為 v{cloud_ver}，並非目前所需最新 GAS 版本 v{REQUIRED_GAS_VERSION}！"
                f"為防止資料結構不一致，目前已全面鎖定試算表寫入改動，請先更新部署新版 Code.gs 並點「🔄 重新驗證版本解鎖」。"
            )
            sync_engine._cloud_gas_version = cloud_ver
            sync_engine._state = "upgrade_required"
            sync_engine._last_error = msg
            logger.warn("SYSTEM", "gas.version_mismatch_blocked", f"已攔截寫入請求 {request.path}：{msg}")
            return jsonify({
                "ok": False,
                "gas_version_mismatch": True,
                "upgrade_required": True,
                "cloud_gas_version": cloud_ver,
                "expected_gas_version": REQUIRED_GAS_VERSION,
                "required_gas_version": REQUIRED_GAS_VERSION,
                "error": msg,
            }), 409
        return None
    drip_lock = threading.Lock()
    drip_status: Dict[str, Any] = {
        "running": False,
        "stop_requested": False,
        "mode": "drip",
        "processed": 0,
        "total": 0,
        "covers_saved": 0,
        "meta_updated": 0,
        "skipped_doujin": 0,
        "skipped_custom": 0,
        "current_title": "",
        "last_run_date": str(storage.get_kv("drip_last_run_date") or ""),
        "last_result": storage.get_kv("drip_last_result") or {},
    }

    _EXT_ALLOWED_ORIGINS = (
        "chrome-extension://",
        "moz-extension://",
        "https://www.melonbooks.co.jp",
        "https://ec.toranoana.jp",
        "https://ecs.toranoana.jp",
        "https://www.bookwalker.com.tw",
        "https://member.bookwalker.com.tw",
        "https://bookwalker.jp",
        "https://www.books.com.tw",
        "https://www.eslite.com",
        "https://www.kingstone.com.tw",
    )

    _last_ext_seen_cache: Dict[str, Any] = dict(storage.get_kv("last_seen_extension") or {})
    _last_ext_write_ts = [0.0]

    @app.before_request
    def _record_extension_version_header():
        if request.method == "OPTIONS":
            return None
        ext_ver = str(request.headers.get("X-BookTracker-Ext-Version") or "").strip()
        origin = str(request.headers.get("Origin") or "").strip()
        is_ext_origin = origin.startswith("chrome-extension://") or origin.startswith("moz-extension://")
        detected_ver = ""
        if ext_ver and re.match(r"^\d+\.\d+(?:\.\d+)*$", ext_ver):
            detected_ver = ext_ver
        elif is_ext_origin or (request.path == "/api/doujin/ping" and request.headers.get("Sec-Fetch-Site") != "same-origin"):
            # 瀏覽器擴充套件已連線，但未夾帶 X-BookTracker-Ext-Version 標頭 → 必為 v4.4.5（含）以下舊版！
            detected_ver = "legacy_4.4.5"

        if detected_ver:
            now_mono = time.monotonic()
            prev_ver = str(_last_ext_seen_cache.get("version") or "")
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            _last_ext_seen_cache["version"] = detected_ver
            _last_ext_seen_cache["seen_at"] = now_str
            if detected_ver != prev_ver or (now_mono - _last_ext_write_ts[0]) >= 60.0:
                _last_ext_write_ts[0] = now_mono
                try:
                    storage.set_kv("last_seen_extension", {"version": detected_ver, "seen_at": now_str})
                except Exception:
                    pass
        return None

    @app.errorhandler(Exception)
    def _handle_unexpected_api_error(exc: Exception):
        """確保所有 /api/* 路由遇到非預期例外時一律回傳 JSON 錯誤並寫入 LOG，絕不回傳 HTML 500 頁面。"""
        from werkzeug.exceptions import HTTPException
        if isinstance(exc, HTTPException):
            if request.path.startswith("/api/"):
                return jsonify({"ok": False, "error": f"HTTP {exc.code}：{exc.description}"}), exc.code
            return exc
        if request.path.startswith("/api/"):
            logger.error("SYSTEM", "api.unhandled_error", f"{request.path} 發生例外：{type(exc).__name__}: {exc}")
            return jsonify({"ok": False, "error": f"本機處理異常（{type(exc).__name__}）：{exc}"}), 500
        raise exc

    @app.after_request
    def _add_extension_cors(resp: Response) -> Response:
        origin = str(request.headers.get("Origin") or "").strip()
        if origin and any(origin.startswith(pfx) for pfx in _EXT_ALLOWED_ORIGINS):
            if (
                request.path.startswith("/api/doujin/")
                or request.path.startswith("/api/covers/")
                or request.path.startswith("/api/books/ingest_ebook")
                or request.path.startswith("/api/books/ingest_store")
                or request.path.startswith("/api/books/ext_")
                or request.path.startswith("/api/extension/")
                or request.path == "/api/config"
            ):
                resp.headers["Access-Control-Allow-Origin"] = origin
                resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
                resp.headers["Access-Control-Allow-Headers"] = "Content-Type, X-BookTracker-Ext-Version"
        return resp

    @app.route("/api/books/ingest_ebook_newbooks", methods=["OPTIONS"])
    @app.route("/api/books/ingest_store_newbooks", methods=["OPTIONS"])
    @app.route("/api/books/ext_match", methods=["OPTIONS"])
    @app.route("/api/books/ext_quick_add", methods=["OPTIONS"])
    @app.route("/api/books/ext_pending_enrich", methods=["OPTIONS"])
    @app.route("/api/books/ext_apply_enrich", methods=["OPTIONS"])
    def _bw_cors_preflight():
        return Response(status=204)

    @app.route("/api/doujin/<path:_sub>", methods=["OPTIONS"])
    def _doujin_cors_preflight(_sub: str):
        return Response(status=204)

    def _enrich_state_rows_with_covers(state_obj: Dict[str, Any]) -> Dict[str, Any]:
        """為試算表快取列附加永久本機封面網址（/api/covers/<key>.webp）或雲端備援網址供書架牆瞬間載入（v5.0.10 改單次 scandir 索引加速 40 倍）。"""
        if not isinstance(state_obj, dict):
            return {}
        cloud_covs = state_obj.get("cover_urls") if isinstance(state_obj.get("cover_urls"), dict) else {}
        cover_idx = build_local_cover_index()
        for field in ("purchased", "wishlist", "ebook_wishlist"):
            for r in (state_obj.get(field) or []):
                if not isinstance(r, dict):
                    continue
                rec_id = str(r.get("系統ID") or "").strip()
                bk = str(r.get("辨識鍵") or "").strip()
                isbn = normalize_isbn(str(r.get("ISBN") or ""))
                title = str(r.get("書名") or "").strip()
                local_u = get_local_cover_url_from_index(cover_idx, isbn=isbn, book_key=bk, record_id=rec_id, title=title)
                cloud_u = cloud_covs.get(rec_id) or cloud_covs.get(isbn) or cloud_covs.get(bk) or ""
                r["_cover_url"] = local_u or cloud_u or ""
                r["_has_local_cover"] = bool(local_u)
        return state_obj

    def _cache_newbook_covers_async(books_list: List[Dict[str, Any]]) -> None:
        """
        v5.0.3：背景將新書封面壓縮保存至 data/covers/ 永久 WebP 圖庫（限量每次最多 60 張）。
        - 寫入逐筆詳細失敗明細至 LOG 中心（書名、來源、ISBN、確切失敗原因與網址），已有略過採總數＋明細折疊。
        - 接入封面失敗帳本（cover_failure_ledger）：連續失敗自動低頻退避（24h→3天→14天，網址變更自動解凍），
          支援使用者一鍵「永久跳過」，且退避期間仍誠實於 LOG 回報歷史未修復失敗數。
        """
        def _worker():
            t0 = time.monotonic()
            saved_cnt = 0
            skipped_local: List[str] = []
            perm_skipped: List[str] = []
            cooldown_failed: List[str] = []
            failed_now: List[str] = []
            custom_keys = set(storage.get_kv("custom_cover_keys") or [])
            ledger = dict(storage.get_kv(COVER_FAILURE_LEDGER_KEY) or {})
            ledger_dirty = False
            now_ts = time.time()

            for b in books_list[:60]:
                img = str(b.get("image_url") or "").strip()
                if not img:
                    continue
                title = str(b.get("title") or "").strip() or "（無書名）"
                store = str(b.get("store") or "").strip() or "未知來源"
                isbn = normalize_isbn(str(b.get("isbn") or ""))
                key = cover_key_for_book(
                    isbn=isbn,
                    book_key=str(b.get("book_key") or ""),
                    title=title,
                )
                if not key:
                    continue
                if key in custom_keys or resolve_local_cover_path(key):
                    skipped_local.append(title)
                    if record_cover_success(ledger, key):
                        ledger_dirty = True
                    continue

                skip_flag, skip_reason = should_skip_cover_attempt(ledger, key, cover_url=img, now_ts=now_ts)
                if skip_flag:
                    ent_prev = ledger.get(key) or {}
                    if skip_reason == "permanent_skip":
                        perm_skipped.append(f"《{title}》（{store}）")
                    else:
                        cooldown_failed.append(
                            f"・《{title}》｜{store}｜原因：{ent_prev.get('last_reason') or '下載失敗'}｜"
                            f"累計失敗 {ent_prev.get('fail_count') or 1} 次（下次重試：{ent_prev.get('next_retry_at') or '—'}）"
                        )
                    continue

                saved_u, reason = save_cover_from_url_detailed(img, key)
                if saved_u:
                    saved_cnt += 1
                    if record_cover_success(ledger, key):
                        ledger_dirty = True
                    time.sleep(0.08)
                else:
                    ent = record_cover_failure(
                        ledger,
                        cover_key=key,
                        title=title,
                        store=store,
                        isbn=isbn,
                        url=img,
                        reason=reason,
                        source="newbooks",
                        now_ts=now_ts,
                    )
                    ledger_dirty = True
                    isbn_part = f"｜ISBN:{isbn}" if isbn else ""
                    failed_now.append(
                        f"・《{title}》｜{store}{isbn_part}｜原因：{reason}｜"
                        f"累計失敗 {ent['fail_count']} 次（下次重試：{ent['next_retry_at']}）｜網址：{img}"
                    )

            if ledger_dirty:
                storage.set_kv(COVER_FAILURE_LEDGER_KEY, ledger)

            if saved_cnt > 0 or failed_now or cooldown_failed:
                detail_blocks: List[str] = []
                if failed_now:
                    detail_blocks.append(f"【本次下載失敗明細（{len(failed_now)} 張）】\n" + "\n".join(failed_now))
                if cooldown_failed:
                    detail_blocks.append(f"【低頻冷卻中（歷史失敗仍未修復，{len(cooldown_failed)} 張）】\n" + "\n".join(cooldown_failed))
                if perm_skipped:
                    detail_blocks.append(f"【已設永久跳過（{len(perm_skipped)} 張）】\n" + "、".join(perm_skipped[:25]) + ("…" if len(perm_skipped) > 25 else ""))
                if skipped_local:
                    detail_blocks.append(f"【已有本機圖略過（共 {len(skipped_local)} 張）】\n" + "、".join(skipped_local[:25]) + ("…" if len(skipped_local) > 25 else ""))

                summary_parts = [
                    f"新存 {saved_cnt} 張",
                    f"已有略過 {len(skipped_local)} 張",
                    f"本次失敗 {len(failed_now)} 張",
                ]
                if cooldown_failed:
                    summary_parts.append(f"低頻冷卻未修復 {len(cooldown_failed)} 張")
                if perm_skipped:
                    summary_parts.append(f"永久跳過 {len(perm_skipped)} 張")
                msg = f"🖼️ 背景新書封面下載完成（{time.monotonic() - t0:.1f}s）：{'、'.join(summary_parts)}"
                details_txt = "\n\n".join(detail_blocks)
                if failed_now or cooldown_failed:
                    logger.warn("MEDIA", "media.cover_vault.newbooks_cached", msg, details=details_txt)
                else:
                    logger.info("MEDIA", "media.cover_vault.newbooks_cached", msg, details=details_txt)

        job_manager.submit(
            kind="cache_newbook_covers",
            label="背景下載新書封面",
            fn=lambda _h: _worker(),
            lock_key="cache_newbook_covers",
            module="MEDIA",
        )

    def _sync_mobile_newbooks_async(books_list: List[Dict[str, Any]], cfg_obj: Dict[str, Any], state_obj: Dict[str, Any]) -> None:
        """將特別關注／追蹤續集／當月前 80 本新書與預算摘要經由 CloudWriteGateway（P4 mobile_newbooks）同步至雲端供手機 App 顯示。"""
        gas = get_gas()
        if not gas.is_configured():
            return
        if state_obj.get("version") and not is_gas_version_exact_match(str(state_obj.get("version")), REQUIRED_GAS_VERSION):
            return
        # 優先排序：特別關注 > 追蹤續集 > 近期出版
        ranked = sorted(
            [b for b in books_list if not b.get("is_blacklisted")],
            key=lambda x: (0 if x.get("is_vip") else (1 if x.get("is_tracked") else 2), str(x.get("publish_date") or "9999")),
        )[:80]
        slim = [
            {
                "title": b.get("title", ""),
                "volume": b.get("volume_label", ""),
                "edition": b.get("edition", "普通版"),
                "author": b.get("author", ""),
                "publisher": b.get("publisher", ""),
                "publish_date": b.get("publish_date", ""),
                "list_price": b.get("list_price") or "",
                "sale_price": b.get("sale_price") or "",
                "isbn": b.get("isbn", ""),
                "store": b.get("store", ""),
                "url": b.get("url", ""),
                "image_url": b.get("image_url", ""),
                "is_vip": bool(b.get("is_vip")),
                "is_tracked": bool(b.get("is_tracked")),
            }
            for b in ranked
        ]
        sync_engine.enqueue_mobile_newbooks(
            {
                "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "newbooks": slim,
                "budget": {"monthly_limit": int(cfg_obj.get("monthly_budget_limit") or 0)},
            },
            reason="fetch_books",
        )

    _DOUJIN_STORE_HINT_RE = re.compile(r"(?:melonbooks|toranoana|メロンブックス|とらのあな|哈密瓜|虎之穴|會場|comiket|\bff\d+|\bcwt\d+)", re.IGNORECASE)

    def _is_doujin_row_for_cover(r: Dict[str, Any]) -> bool:
        """判斷此列是否為同人誌／哈密瓜／虎之穴來源，供商業書補封面精準排除不互搶。"""
        if clean_circle_name(r.get("社團") or ""):
            return True
        if "同人" in str(r.get("版本") or ""):
            return True
        u_low = str(r.get("連結") or "").lower()
        if "melonbooks.co.jp" in u_low or "toranoana.jp" in u_low:
            return True
        st_s = str(r.get("書店來源") or "")
        if _DOUJIN_STORE_HINT_RE.search(st_s):
            return True
        return False

    def run_daily_drip_backfill(
        force: bool = False,
        max_override: int = 0,
        unlimited: bool = False,
        mode: str = "drip",
        ignore_cooldown: bool = False,
    ) -> Dict[str, Any]:
        """
        v4.5.1：商業書 4 執行緒並發高速補封面與缺漏資料引擎（方案 A）
        - 嚴格排除同人本（改由同人社團清單反查專職負責），避免浪費配額或 AniList 抓錯封面污染同人書架。
        - 100% 尊重並跳過手動上傳／手動替換鎖定之封面（custom_cover_keys）。
        - 支援每日滴灌（預設 20 本）與「⚡ 高速補商業書封面（無上限・4 執行緒並發・快車道直抓連結優先・可隨時暫停・每 10 張即時存檔推雲端）」。
        - 與同人背景校正互斥防呆，不並發搶寫封面庫。
        """
        cfg = load_config()
        dcfg = cfg.get("drip_backfill") or {}
        if not force and not dcfg.get("enabled", True):
            return {"ok": True, "skipped": True, "reason": "disabled"}

        today_str = datetime.now().strftime("%Y-%m-%d")
        if not force and str(storage.get_kv("drip_last_run_date") or "") == today_str:
            return {"ok": True, "skipped": True, "reason": "already_ran_today"}

        if local_audit_state.get("running"):
            return {
                "ok": False,
                "busy": True,
                "error": "同人背景校正／反查封面正在執行中，請稍候完成或先暫停再啟動商業書補封面",
            }

        with drip_lock:
            if drip_status["running"]:
                return {"ok": True, "busy": True, "status": dict(drip_status)}
            drip_status["running"] = True
            drip_status["stop_requested"] = False
            drip_status["mode"] = "fast_covers" if mode == "fast_covers" else ("unlimited" if unlimited else "drip")

        t_all = time.monotonic()
        try:
            covers_only_fast = (mode == "fast_covers")
            daily_limit = max(1, min(int(max_override or dcfg.get("daily_limit") or 20), 200))
            cooldown_days = max(1, int(dcfg.get("cooldown_days") or 30))
            cooldown_map: Dict[str, str] = dict(storage.get_kv("drip_cooldown") or {})
            cover_ledger: Dict[str, Any] = dict(storage.get_kv(COVER_FAILURE_LEDGER_KEY) or {})
            cover_ledger_dirty = False
            custom_cover_keys = set(storage.get_kv("custom_cover_keys") or [])
            today_ord = datetime.now().toordinal()
            now_ts_drip = time.time()

            def _in_cooldown(key: str) -> bool:
                skip_l, reason_l = should_skip_cover_attempt(cover_ledger, key, now_ts=now_ts_drip)
                if skip_l and reason_l == "permanent_skip":
                    return True
                if ignore_cooldown:
                    return False
                if skip_l:
                    return True
                ds = cooldown_map.get(key)
                if not ds:
                    return False
                try:
                    return (today_ord - datetime.strptime(ds[:10], "%Y-%m-%d").toordinal()) < cooldown_days
                except Exception:
                    return False

            state = storage.get_kv("sheet_state") or {}
            phys_pubs = cfg.get("physical_publishers") or ["東立"]
            scrapers = load_external_scrapers(cfg.get("enabled_scrapers"))
            candidates: List[tuple] = []
            skipped_doujin = 0
            skipped_custom = 0
            for stype, field in (("purchased", "purchased"), ("physical", "wishlist"), ("ebook", "ebook_wishlist")):
                for r in (state.get(field) or []):
                    title = str(r.get("書名") or "").strip()
                    if not title:
                        continue
                    # 嚴格排除同人本（交給同人反查專職處理）
                    if _is_doujin_row_for_cover(r):
                        skipped_doujin += 1
                        continue
                    rec_id = str(r.get("系統ID") or "").strip()
                    bk = str(r.get("辨識鍵") or title).strip()
                    isbn = normalize_isbn(str(r.get("ISBN") or ""))
                    ckey = cover_key_for_book(isbn=isbn, book_key=bk, record_id=rec_id, title=title)
                    is_custom = ckey in custom_cover_keys
                    if is_custom:
                        skipped_custom += 1
                    has_local_cov = bool(resolve_local_cover_path(ckey)) or is_custom
                    missing_meta = not (r.get("ISBN") and r.get("作者") and r.get("出版社") and r.get("出版日"))
                    need_this = (not has_local_cov) if covers_only_fast else ((not has_local_cov) or missing_meta)
                    if need_this and not _in_cooldown(ckey):
                        candidates.append((stype, r, ckey, has_local_cov, missing_meta))

            batch = candidates if unlimited else candidates[:daily_limit]
            drip_status["total"] = len(batch)
            drip_status["processed"] = 0
            drip_status["covers_saved"] = 0
            drip_status["meta_updated"] = 0
            drip_status["skipped_doujin"] = skipped_doujin
            drip_status["skipped_custom"] = skipped_custom
            drip_status["current_title"] = ""
            if not batch:
                if not unlimited:
                    storage.set_kv("drip_last_run_date", today_str)
                res_empty = {
                    "ok": True,
                    "mode": drip_status["mode"],
                    "processed": 0,
                    "covers_saved": 0,
                    "meta_updated": 0,
                    "skipped_doujin": skipped_doujin,
                    "skipped_custom": skipped_custom,
                    "remaining": 0,
                    "stopped": False,
                    "ran_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
                }
                storage.set_kv("drip_last_result", res_empty)
                drip_status["last_run_date"] = today_str
                drip_status["last_result"] = res_empty
                return res_empty

            progress_lock = threading.Lock()
            counters = {"processed": 0, "covers_saved": 0, "meta_updated": 0, "failed": 0}
            cover_url_updates: List[Dict[str, Any]] = []
            sheet_meta_updates: List[Dict[str, Any]] = []
            pending_cloud_covs: List[Dict[str, Any]] = []
            failed_details: List[str] = []

            def _process_one(entry: tuple) -> None:
                if drip_status.get("stop_requested"):
                    return
                stype, r, ckey, has_local_cov, missing_meta = entry
                title = str(r.get("書名") or "").strip()
                rec_id = str(r.get("系統ID") or "").strip()
                bk = str(r.get("辨識鍵") or title).strip()
                isbn = normalize_isbn(str(r.get("ISBN") or ""))
                prod_url = str(r.get("連結") or "").strip()

                with progress_lock:
                    drip_status["current_title"] = title

                item = BookItem.from_raw(
                    {
                        "title": title,
                        "author": r.get("作者", ""),
                        "publisher": r.get("出版社", ""),
                        "publish_date": r.get("出版日", ""),
                        "list_price": r.get("定價", ""),
                        "sale_price": r.get("優惠價", ""),
                        "store": r.get("書店來源", ""),
                        "url": prod_url,
                        "isbn": isbn,
                    },
                    physical_publishers=phys_pubs,
                )
                hit_any = False
                updated = False
                try:
                    t0 = time.monotonic()
                    # 快車道 1（0.3s）：若已有商品連結且缺封面，優先直抓商品頁主圖，免跑全書店搜尋！
                    if not has_local_cov and ckey not in custom_cover_keys and prod_url.startswith(("http://", "https://")):
                        try:
                            page_img = extract_cover_url_from_page(prod_url, timeout=8)
                            if page_img:
                                item.image_url = page_img
                        except Exception:
                            pass

                    # 快車道 2：仍缺封面，或（非純補圖模式且缺中繼欄位）時，執行精準書目查詢
                    need_enrich = (not item.image_url and not has_local_cov) or (not covers_only_fast and missing_meta)
                    if need_enrich and not drip_status.get("stop_requested"):
                        _, updated = enrich_single_book(
                            item,
                            scrapers,
                            storage,
                            use_cache=True,
                            physical_publishers=phys_pubs,
                            require_isbn=True,
                            weights=cfg.get("enrich_weights"),
                            config=cfg,
                        )

                    # 快車道 3：仍缺封面時再走跨店／AniList／openBD 補圖
                    if not item.image_url and not has_local_cov and not drip_status.get("stop_requested"):
                        try:
                            resolve_missing_covers([item], scrapers, config=cfg)
                        except Exception:
                            pass

                    # 雙重防線：絕對不覆蓋手動鎖定封面 custom_cover_keys
                    saved_cov_entry = None
                    cov_fail_reason = ""
                    if not has_local_cov and ckey not in custom_cover_keys:
                        if item.image_url:
                            saved_u_d, cov_reason = save_cover_from_url_detailed(item.image_url, ckey, overwrite=False)
                            if saved_u_d:
                                hit_any = True
                                saved_cov_entry = {
                                    "cover_key": ckey,
                                    "record_id": rec_id,
                                    "book_key": bk,
                                    "isbn": item.isbn or isbn,
                                    "title": title,
                                    "cover_url": item.image_url,
                                    "is_jp_cover": bool(item.cover_is_jp or is_jp_cover_url(item.image_url)),
                                    "prod_url": prod_url,
                                    "store": str(r.get("書店來源") or ""),
                                    "publisher": str(r.get("出版社") or ""),
                                    "publish_date": str(r.get("出版日") or ""),
                                }
                            else:
                                cov_fail_reason = cov_reason
                        else:
                            cov_fail_reason = "各書店與備援圖庫皆查無可用封面網址"

                    meta_entry = None
                    if updated and missing_meta:
                        upd_fields: Dict[str, Any] = {}
                        if not r.get("作者") and item.author:
                            upd_fields["author"] = item.author
                            r["作者"] = item.author
                        if not r.get("出版社") and item.publisher:
                            upd_fields["publisher"] = item.publisher
                            r["出版社"] = item.publisher
                        if not r.get("出版日") and item.publish_date:
                            upd_fields["publish_date"] = item.publish_date
                            r["出版日"] = item.publish_date
                        if not r.get("ISBN") and item.isbn:
                            upd_fields["isbn"] = item.isbn
                            r["ISBN"] = item.isbn
                        if not r.get("定價") and item.list_price:
                            upd_fields["list_price"] = item.list_price
                            r["定價"] = item.list_price
                        if not r.get("優惠價") and item.sale_price:
                            upd_fields["sale_price"] = item.sale_price
                            r["優惠價"] = item.sale_price
                        if upd_fields:
                            hit_any = True
                            meta_entry = {
                                "sheet_type": stype,
                                "record_id": rec_id,
                                "book_key": bk,
                                "orig_title": title,
                                "orig_isbn": isbn,
                                "updates": upd_fields,
                            }

                    flush_chunk: List[Dict[str, Any]] = []
                    with progress_lock:
                        counters["processed"] += 1
                        drip_status["processed"] = counters["processed"]
                        if saved_cov_entry:
                            counters["covers_saved"] += 1
                            drip_status["covers_saved"] = counters["covers_saved"]
                            cover_url_updates.append(saved_cov_entry)
                            pending_cloud_covs.append(saved_cov_entry)
                            if record_cover_success(cover_ledger, ckey):
                                nonlocal cover_ledger_dirty
                                cover_ledger_dirty = True
                            if len(pending_cloud_covs) >= 10:
                                flush_chunk = list(pending_cloud_covs)
                                pending_cloud_covs.clear()
                        elif cov_fail_reason:
                            counters["failed"] += 1
                            ent_f = record_cover_failure(
                                cover_ledger,
                                cover_key=ckey,
                                title=title,
                                store=str(r.get("書店來源") or r.get("出版社") or ""),
                                isbn=isbn,
                                url=item.image_url or prod_url,
                                reason=cov_fail_reason,
                                source="drip_backfill",
                            )
                            cover_ledger_dirty = True
                            failed_details.append(
                                f"・《{title}》｜{str(r.get('出版社') or r.get('書店來源') or '未標示')}｜原因：{cov_fail_reason}｜"
                                f"累計失敗 {ent_f['fail_count']} 次（下次重試：{ent_f['next_retry_at']}）"
                            )
                        if meta_entry:
                            counters["meta_updated"] += 1
                            drip_status["meta_updated"] = counters["meta_updated"]
                            sheet_meta_updates.append(meta_entry)
                        if not hit_any:
                            cooldown_map[ckey] = today_str
                    if flush_chunk:
                        try:
                            _record_and_push_cover_urls(flush_chunk, async_push=True)
                            _bump_local_data_seq()
                        except Exception:
                            pass
                    # 輕量友善節流（4 執行緒並發下兼顧速度與不觸發書店風控）
                    if (time.monotonic() - t0) > 0.12:
                        time.sleep(0.22)
                except Exception as exc_one:
                    with progress_lock:
                        counters["processed"] += 1
                        counters["failed"] += 1
                        drip_status["processed"] = counters["processed"]
                        cooldown_map[ckey] = today_str
                        failed_details.append(f"・《{title}》｜處理例外：{type(exc_one).__name__}: {exc_one}")

            max_workers = 4 if len(batch) >= 4 else max(1, len(batch))
            with ThreadPoolExecutor(max_workers=max_workers) as ex:
                futs = [ex.submit(_process_one, ent) for ent in batch]
                for fu in as_completed(futs):
                    try:
                        fu.result()
                    except Exception:
                        pass

            covers_saved = counters["covers_saved"]
            meta_updated = counters["meta_updated"]
            processed_cnt = counters["processed"]
            stopped = bool(drip_status.get("stop_requested"))

            storage.set_kv("drip_cooldown", cooldown_map)
            if cover_ledger_dirty:
                storage.set_kv(COVER_FAILURE_LEDGER_KEY, cover_ledger)
            if not unlimited and not stopped:
                storage.set_kv("drip_last_run_date", today_str)
            if meta_updated > 0:
                _save_sheet_state_with_meta(state)

            if pending_cloud_covs:
                try:
                    _record_and_push_cover_urls(list(pending_cloud_covs), async_push=True)
                    pending_cloud_covs.clear()
                except Exception:
                    pass
            # 若本輪有新存下日文版臨時封面，自動納入 jp_cover_watchlist 持續背景監測換台版！
            jp_newly_saved = [x for x in cover_url_updates if x.get("is_jp_cover")]
            if jp_newly_saved:
                try:
                    wl_now = dict(storage.get_kv("jp_cover_watchlist") or {})
                    now_s = datetime.now().isoformat(timespec="seconds")
                    for ent_jp in jp_newly_saved:
                        k_jp = str(ent_jp.get("cover_key") or "")
                        if k_jp and k_jp not in wl_now:
                            wl_now[k_jp] = {
                                "cover_key": k_jp,
                                "title": str(ent_jp.get("title") or ""),
                                "isbn": str(ent_jp.get("isbn") or ""),
                                "url": str(ent_jp.get("prod_url") or ""),
                                "store": str(ent_jp.get("store") or ""),
                                "publisher": str(ent_jp.get("publisher") or ""),
                                "publish_date": str(ent_jp.get("publish_date") or ""),
                                "jp_url": str(ent_jp.get("cover_url") or ""),
                                "first_seen_at": now_s,
                                "last_checked_at": now_s,
                                "retired": False,
                            }
                    storage.set_kv("jp_cover_watchlist", wl_now)
                except Exception:
                    pass
            if covers_saved > 0 or meta_updated > 0:
                _bump_local_data_seq()

            if sheet_meta_updates:
                try:
                    sync_engine.enqueue({
                        "op": "batch_patch",
                        "sheet_type": "mixed",
                        "items": sheet_meta_updates,
                        "orig_title": f"滴灌補齊欄位 {len(sheet_meta_updates)} 本",
                    })
                except Exception:
                    pass

            ledger_sum = summarize_cover_failure_ledger(cover_ledger)
            res = {
                "ok": True,
                "mode": drip_status["mode"],
                "processed": processed_cnt,
                "covers_saved": covers_saved,
                "meta_updated": meta_updated,
                "failed": counters["failed"],
                "skipped_doujin": skipped_doujin,
                "skipped_custom": skipped_custom,
                "remaining": max(0, len(candidates) - processed_cnt),
                "stopped": stopped,
                "elapsed_sec": round(time.monotonic() - t_all, 1),
                "ran_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            }
            storage.set_kv("drip_last_result", res)
            drip_status["last_run_date"] = today_str
            drip_status["last_result"] = res
            mode_lbl = "⚡ 高速補商業書封面" if (unlimited or covers_only_fast) else "🐢 每日滴灌補商業書"
            honest_tail = f"・目前帳本累積未修復封面 {ledger_sum['active_failed']} 張（永久跳過 {ledger_sum['permanent_skip_count']} 張）" if ledger_sum["total"] > 0 else ""
            drip_msg = (
                f"{mode_lbl}{'（已手動暫停）' if stopped else '完成'}（{res['elapsed_sec']}s）："
                f"處理 {processed_cnt} 本（新存永久封面 {covers_saved} 張・補齊欄位 {meta_updated} 本・"
                f"本次失敗 {counters['failed']} 本・已略過同人本 {skipped_doujin} 本／手動封面 {skipped_custom} 本・"
                f"尚餘 {res['remaining']} 本{honest_tail}）"
            )
            drip_details = (
                f"【本次補圖失敗明細（{len(failed_details)} 筆）】\n" + "\n".join(failed_details[:100])
                + (f"\n...（其餘 {len(failed_details) - 100} 筆請至「表單管理 → 封面下載失敗管理」檢視）" if len(failed_details) > 100 else "")
            ) if failed_details else ""
            if failed_details:
                logger.warn("MEDIA", "media.drip_backfill.done", drip_msg, details=drip_details)
            else:
                logger.success("MEDIA", "media.drip_backfill.done", drip_msg)
            # 同步順道執行一輪「日文版→台版封面」自動背景巡檢（不阻塞主流程）
            if not stopped:
                try:
                    run_jp_cover_upgrade_patrol(force_all=False, max_checks=20)
                except Exception:
                    pass
            return res
        finally:
            with drip_lock:
                drip_status["running"] = False
                drip_status["stop_requested"] = False

    # ==================== v5.0.2：全書店／全出版社日文封面自動監測換台版（含回溯書架＋滿 210 天停止巡檢） ====================
    jp_patrol_lock = threading.Lock()

    def _sync_jp_cover_watchlist() -> Dict[str, Dict[str, Any]]:
        """自動回溯現有書架（cover_source_urls）與每日新書（latest_fetch），將所有日文版封面納入監測清單（排除手動鎖定封面）。"""
        wl: Dict[str, Dict[str, Any]] = dict(storage.get_kv("jp_cover_watchlist") or {})
        custom_keys = set(storage.get_kv("custom_cover_keys") or [])
        src_urls: Dict[str, str] = dict(storage.get_kv("cover_source_urls") or {})
        state_cur = storage.get_kv("sheet_state") or {}
        now_iso = datetime.now().isoformat(timespec="seconds")
        dirty = False

        # 移除已被使用者手動上傳／覆蓋鎖定的封面
        for ck in list(wl.keys()):
            if ck in custom_keys:
                wl.pop(ck, None)
                dirty = True

        # 建立 ckey -> 書目中繼資料對照表（來自書庫三表）
        row_by_ck: Dict[str, Dict[str, Any]] = {}
        for field in ("purchased", "wishlist", "ebook_wishlist"):
            for r in (state_cur.get(field) or []):
                if not isinstance(r, dict) or _is_doujin_row_for_cover(r):
                    continue
                t = str(r.get("書名") or "").strip()
                if not t:
                    continue
                rec_id = str(r.get("系統ID") or "").strip()
                bk = str(r.get("辨識鍵") or t).strip()
                isbn = normalize_isbn(str(r.get("ISBN") or ""))
                ck = cover_key_for_book(isbn=isbn, book_key=bk, record_id=rec_id, title=t)
                if ck:
                    row_by_ck[ck] = {
                        "cover_key": ck,
                        "record_id": rec_id,
                        "book_key": bk,
                        "title": t,
                        "isbn": isbn,
                        "url": str(r.get("連結") or "").strip(),
                        "store": str(r.get("書店來源") or "").strip(),
                        "publisher": str(r.get("出版社") or "").strip(),
                        "publish_date": str(r.get("出版日") or "").strip(),
                    }

        # 1. 回溯書架既有封面：凡 cover_source_urls 指向 AniList / openBD 等日文圖源者自動納入監測！
        for ck, u in src_urls.items():
            if ck in custom_keys or not is_jp_cover_url(str(u or "")):
                continue
            if ck in wl:
                continue
            meta = row_by_ck.get(ck)
            if not meta:
                continue
            wl[ck] = {
                **meta,
                "jp_url": str(u),
                "first_seen_at": now_iso,
                "last_checked_at": "",
                "retired": False,
            }
            dirty = True

        # 2. 掃描最新抓書清單（latest_fetch）：凡使用日文版封面者納入監測
        lf = storage.get_kv("latest_fetch") or {}
        for b in (lf.get("books") or []):
            if not isinstance(b, dict):
                continue
            img_u = str(b.get("image_url") or "")
            if not (b.get("cover_is_jp") or is_jp_cover_url(img_u)):
                continue
            t = str(b.get("title") or "").strip()
            isbn = normalize_isbn(str(b.get("isbn") or ""))
            bk = str(b.get("book_key") or t).strip()
            ck = cover_key_for_book(isbn=isbn, book_key=bk, title=t)
            if not ck or ck in custom_keys or ck in wl:
                continue
            wl[ck] = {
                "cover_key": ck,
                "record_id": "",
                "book_key": bk,
                "title": t,
                "isbn": isbn,
                "url": str(b.get("url") or "").strip(),
                "store": str(b.get("store") or "").strip(),
                "publisher": str(b.get("publisher") or "").strip(),
                "publish_date": str(b.get("publish_date") or "").strip(),
                "original_name": str(b.get("original_name") or "").strip(),
                "jp_url": img_u,
                "first_seen_at": now_iso,
                "last_checked_at": "",
                "retired": False,
            }
            dirty = True

        if dirty:
            storage.set_kv("jp_cover_watchlist", wl)
        return wl

    def run_jp_cover_upgrade_patrol(force_all: bool = False, max_checks: int = 25) -> Dict[str, Any]:
        """
        v5.0.2 全自動背景日文版→台版封面升級巡檢：
        - 0–180 天每 24h 檢查一次、180–210 天每 7 天低頻檢查、滿 210 天自動停止巡檢（retired=True）
        - 找到真實台版封面時自動覆寫本機圖庫、更新 latest_fetch 與手機雲端索引並寫入 MEDIA LOG
        """
        if not jp_patrol_lock.acquire(blocking=False):
            return {"ok": True, "busy": True}
        try:
            wl = _sync_jp_cover_watchlist()
            custom_keys = set(storage.get_kv("custom_cover_keys") or [])
            cfg = load_config()
            scrapers = load_external_scrapers(cfg.get("enabled_scrapers"))
            now_dt = datetime.now()
            now_iso = now_dt.isoformat(timespec="seconds")

            checked = 0
            upgraded = 0
            retired = 0
            dirty = False
            cloud_pushes: List[Dict[str, Any]] = []
            upgraded_map: Dict[str, str] = {}

            for ck, entry in list(wl.items()):
                if not isinstance(entry, dict) or entry.get("retired"):
                    continue
                if ck in custom_keys:
                    wl.pop(ck, None)
                    dirty = True
                    continue
                sched = evaluate_jp_monitor_schedule(
                    str(entry.get("first_seen_at") or now_iso),
                    str(entry.get("last_checked_at") or ""),
                    now=now_dt,
                )
                if sched == "retire":
                    entry["retired"] = True
                    entry["retired_at"] = now_iso
                    retired += 1
                    dirty = True
                    logger.info(
                        "MEDIA",
                        "media.cover.jp_monitor_retired",
                        f"已滿 210 天仍無台版封面，自動停止監測：{entry.get('title') or ck}",
                    )
                    continue
                if not force_all and sched != "check":
                    continue
                if checked >= max_checks:
                    break
                checked += 1
                tw_url, tw_src = check_tw_cover_upgrade(entry, scrapers)
                if tw_url:
                    # 覆寫本機永久圖庫（若有本機檔或屬書庫書）
                    if resolve_local_cover_path(ck) or entry.get("record_id"):
                        save_cover_from_url(tw_url, ck, overwrite=True)
                    src_urls = dict(storage.get_kv("cover_source_urls") or {})
                    src_urls[ck] = tw_url
                    storage.set_kv("cover_source_urls", src_urls)
                    cloud_pushes.append({
                        "cover_key": ck,
                        "record_id": str(entry.get("record_id") or ""),
                        "book_key": str(entry.get("book_key") or ""),
                        "isbn": str(entry.get("isbn") or ""),
                        "title": str(entry.get("title") or ""),
                        "cover_url": tw_url,
                    })
                    upgraded_map[ck] = tw_url
                    wl.pop(ck, None)
                    upgraded += 1
                    dirty = True
                    logger.success(
                        "MEDIA",
                        "media.cover.jp_upgraded_to_tw",
                        f"🖼️ 已自動將《{entry.get('title') or ck}》由日文版封面升級為台版封面（來源：{tw_src}）",
                    )
                else:
                    entry["last_checked_at"] = now_iso
                    dirty = True

            if dirty:
                storage.set_kv("jp_cover_watchlist", wl)

            # 同步更新 latest_fetch 內的封面網址
            if upgraded_map:
                lf = storage.get_kv("latest_fetch") or {}
                if isinstance(lf, dict) and isinstance(lf.get("books"), list):
                    lf_changed = False
                    for b in lf["books"]:
                        if not isinstance(b, dict):
                            continue
                        t = str(b.get("title") or "").strip()
                        isbn = normalize_isbn(str(b.get("isbn") or ""))
                        bk = str(b.get("book_key") or t).strip()
                        bck = cover_key_for_book(isbn=isbn, book_key=bk, title=t)
                        if bck in upgraded_map:
                            b["image_url"] = upgraded_map[bck]
                            b["cover_is_jp"] = False
                            lf_changed = True
                    if lf_changed:
                        storage.set_kv("latest_fetch", lf)
                try:
                    _record_and_push_cover_urls(cloud_pushes, async_push=True)
                    _bump_local_data_seq()
                except Exception:
                    pass

            active_cnt = sum(1 for v in wl.values() if isinstance(v, dict) and not v.get("retired"))
            retired_cnt = sum(1 for v in wl.values() if isinstance(v, dict) and v.get("retired"))
            return {
                "ok": True,
                "checked": checked,
                "upgraded": upgraded,
                "retired_now": retired,
                "active_count": active_cnt,
                "retired_count": retired_cnt,
            }
        finally:
            jp_patrol_lock.release()

    last_rev_check_ts = [0.0]
    rev_check_lock = threading.Lock()
    last_orphan_check_ts = [0.0]

    def _collect_active_cover_keys(state_obj: Dict[str, Any] | None = None) -> set:
        st = state_obj if isinstance(state_obj, dict) else (storage.get_kv("sheet_state") or {})
        keys = set()
        for field in ("purchased", "wishlist", "ebook_wishlist"):
            for r in (st.get(field) or []):
                if not isinstance(r, dict):
                    continue
                k = cover_key_for_book(
                    isbn=str(r.get("ISBN") or ""),
                    book_key=str(r.get("辨識鍵") or ""),
                    title=str(r.get("書名") or ""),
                    record_id=str(r.get("系統ID") or ""),
                )
                if k:
                    keys.add(k)
        # 一併納入近期本機新書快取，避免剛抓的新書封面被誤標成孤兒
        if keys:
            for nb in (storage.get_books() or []):
                if not isinstance(nb, dict):
                    continue
                k = cover_key_for_book(
                    isbn=str(nb.get("isbn") or ""),
                    book_key=str(nb.get("book_key") or ""),
                    title=str(nb.get("title") or ""),
                )
                if k:
                    keys.add(k)
        return keys

    def run_orphan_cover_reconcile(state_obj: Dict[str, Any] | None = None, *, force: bool = False, grace_hours: int = 48) -> Dict[str, Any]:
        """v4.2.0：安全比對無對應書籍之孤兒封面圖檔，標記 48 小時緩衝排程並清理逾期檔案。"""
        now_m = time.monotonic()
        if not force and (now_m - last_orphan_check_ts[0]) < 600.0:
            sched = storage.get_kv("orphan_cover_schedule") or {}
            return {"ok": True, "throttled": True, "pending_count": len(sched)}
        active_keys = _collect_active_cover_keys(state_obj)
        sched_cur = storage.get_kv("orphan_cover_schedule") or {}
        res = reconcile_orphan_covers(active_keys, sched_cur, grace_hours=grace_hours)
        if not res.get("skipped"):
            last_orphan_check_ts[0] = now_m
            storage.set_kv("orphan_cover_schedule", res["schedule_map"])
            if res.get("deleted_count", 0) > 0:
                mb = res.get("freed_bytes", 0) / (1024 * 1024)
                logger.info(
                    "MEDIA",
                    "cover_vault.orphan_cleaned",
                    f"🧹 已自動清理 {res['deleted_count']} 張逾 2 天未使用的孤兒封面圖檔（釋放 {mb:.2f} MB）",
                )
            elif res.get("newly_scheduled", 0) > 0:
                logger.info(
                    "MEDIA",
                    "cover_vault.orphan_scheduled",
                    f"⏳ 偵測到 {res['newly_scheduled']} 張閒置封面圖檔，已排入 2 天後自動刪除排程（期間書單救回將自動取消）",
                )
        return {"ok": True, **{k: v for k, v in res.items() if k != "schedule_map"}}

    def _sync_local_sheet_row_counts(state_obj: Dict[str, Any]) -> None:
        """v5.0.10：每次本機更新書單時即時同步 state['sheets'] 內三大主分頁筆數，讓「表單現行狀態」零延遲反應。"""
        if not isinstance(state_obj, dict):
            return
        sheets = state_obj.get("sheets")
        if not isinstance(sheets, list):
            return
        live_counts = {
            "待購買清單": len(state_obj.get("wishlist") or []),
            "電子書待購買清單": len(state_obj.get("ebook_wishlist") or []),
            "已購買清單(新)": len(state_obj.get("purchased") or []),
        }
        for s in sheets:
            if isinstance(s, dict):
                nm = str(s.get("name") or "")
                if nm in live_counts:
                    s["rows"] = live_counts[nm]

    def _save_sheet_state_with_meta(state_obj: Dict[str, Any]) -> Dict[str, Any]:
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _sync_local_sheet_row_counts(state_obj)
        storage.set_kv("sheet_state", state_obj)
        storage.set_kv("sheet_state_synced_at", now_str)
        last_rev_check_ts[0] = time.monotonic()
        _bump_local_data_seq()
        # v4.3.4：只要抓回雲端最新 state 帶回 version，立即同步至 sync_engine 避免切分頁殘留舊版鎖定！
        st_ver = str((state_obj or {}).get("version") or "").strip()
        if st_ver:
            sync_engine.set_cloud_gas_version(st_ver, auto_flush_if_pending=True)
        if (state_obj.get("purchased") or state_obj.get("wishlist") or state_obj.get("ebook_wishlist")):
            try:
                run_orphan_cover_reconcile(state_obj, force=False)
            except Exception:
                pass
        return state_obj

    def _push_undo_snapshot(
        op_type: str,
        label: str,
        summary: str,
        restore_rows: List[Dict[str, Any]] | None = None,
        revert_updates: List[Dict[str, Any]] | None = None,
        revert_moves: List[Dict[str, Any]] | None = None,
    ) -> Dict[str, Any]:
        """v3.0.5：將受影響書籍的完整原始資料寫入本機 SQLite 還原點（保留最近 15 筆操作）。"""
        r_rows = list(restore_rows or [])
        r_upds = list(revert_updates or [])
        r_mvs = list(revert_moves or [])
        entry = {
            "id": str(uuid.uuid4())[:8],
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "op_type": op_type,
            "label": label,
            "summary": summary[:220],
            "count": len(r_rows) + len(r_upds) + sum(len(m.get("items") or []) for m in r_mvs),
            "restored": False,
            "restored_at": "",
            "restore_rows": r_rows,
            "revert_updates": r_upds,
            "revert_moves": r_mvs,
        }
        hist = list(storage.get_kv("sheet_undo_history") or [])
        hist.insert(0, entry)
        storage.set_kv("sheet_undo_history", hist[:15])
        return entry

    def _backup_sheet_state_json(tag: str) -> str:
        """v3.0.5：執行全表重寫型操作（如刷新修正）前，於 data/sheet_backups/ 自動保留本機 JSON 快照（最多留 5 份）。"""
        try:
            cur = storage.get_kv("sheet_state") or {}
            if not cur:
                return ""
            bdir = get_app_root() / "data" / "sheet_backups"
            bdir.mkdir(parents=True, exist_ok=True)
            fname = f"sheet_backup_{tag}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
            fpath = bdir / fname
            fpath.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
            old_files = sorted(bdir.glob("sheet_backup_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
            for old_p in old_files[5:]:
                try:
                    old_p.unlink()
                except OSError:
                    pass
            return str(fpath)
        except Exception:
            return ""

    def _reconcile_after_write_error(gas: GasClient, pre_rev: int, op_label: str) -> Dict[str, Any]:
        """v3.0.5：寫入失敗／逾時後自動與雲端版本戳對帳，防止逾時其實已成功卻盲目重送導致重複刪除。"""
        try:
            if not gas.is_configured():
                return {"reconciled": False, "cloud_applied": False, "message": "尚未設定 GAS 網址"}
            rev_info = gas.check_revision()
            cloud_rev = int((rev_info or {}).get("revision") or 0)
            if pre_rev > 0 and cloud_rev > pre_rev:
                fresh = gas.get_state()
                if isinstance(fresh, dict):
                    _save_sheet_state_with_meta(fresh)
                msg = (
                    f"✅ 雲端自動對帳結果：試算表版本戳已前進（v#{pre_rev} → v#{cloud_rev}），"
                    f"代表「{op_label}」其實已在雲端完成！系統已自動同步最新書單，請勿重複送出。"
                )
                logger.warn("BOOKS", "sheet.reconcile.applied", msg)
                return {"reconciled": True, "cloud_applied": True, "cloud_revision": cloud_rev, "message": msg}
            msg = (
                f"🛡️ 雲端自動對帳結果：試算表版本戳維持 v#{cloud_rev or pre_rev}（完全未變動），"
                f"「{op_label}」尚未寫入，請確認網路／GAS 版本後可安心重試。"
            )
            return {"reconciled": True, "cloud_applied": False, "cloud_revision": cloud_rev, "message": msg}
        except Exception as rec_exc:
            return {
                "reconciled": False,
                "cloud_applied": False,
                "message": f"⚠️ 目前仍無法連線雲端對帳（{rec_exc}）；待網路恢復後請先按「🔄 重新同步試算表」確認狀態，再決定是否重試。",
            }

    def _can_use_local_first(state_obj: Dict[str, Any] | None = None, explicit: bool = False) -> bool:
        """v4.3.3：判斷是否啟用電腦端 Local-First 毫秒本機寫入（相容 GAS v4+；舊版或 mock 測試自動退回直寫）。"""
        if explicit:
            return True
        if not sync_engine.is_enabled():
            return False
        st = state_obj if isinstance(state_obj, dict) else (storage.get_kv("sheet_state") or {})
        ver = str(st.get("version") or sync_engine._cloud_gas_version or "").strip()
        return is_gas_v4_compatible(ver)

    def _ensure_outbox_flushed_for_heavy_op(op_label: str) -> tuple[bool, str]:
        """v4.3.3 防呆補強 ③：執行全表重寫型操作前，先強制將本機 Outbox 待傳變更沖刷上雲端。"""
        if not (sync_engine.has_pending() or sync_engine.is_flushing()):
            return True, ""
        fl = sync_engine.flush_before_pull_or_heavy_op(wait_timeout=10.0)
        if not fl.get("ok"):
            err_msg = (
                f"🛡️ 執行「{op_label}」前需先將本機尚待上傳的 {fl.get('pending_count', 0)} 筆變更同步上雲端，"
                f"但目前推送失敗（{fl.get('error', '無法連線')}）。已中止操作以保護您的本機新紀錄，請待連線恢復後重試！"
            )
            logger.warn("SYNC", "sync.heavy_op.flush_blocked", err_msg)
            return False, err_msg
        return True, ""

    def _local_merge_purchased_rows(
        state_obj: Dict[str, Any],
        books_dicts: List[Dict[str, Any]],
        today_str: str,
    ) -> Dict[str, int]:
        """v4.3.3：本機端鏡像 GAS `mergePurchasedBooks_`（含同書去重與實體+電子雙版本自動升級）。"""
        pur_rows = state_obj.setdefault("purchased", [])
        by_key: Dict[str, Dict[str, Any]] = {}
        by_title_norm: Dict[str, Dict[str, Any]] = {}
        by_isbn: Dict[str, Dict[str, Any]] = {}

        def _tnorm(s: str) -> str:
            return re.sub(r"[\s　\-－_~～!！?？:：()（）\[\]【】「」『』/／・.。、,，]+", "", unicodedata.normalize("NFKC", str(s or "")).lower())

        for r in pur_rows:
            rk = str(r.get("辨識鍵") or "").strip()
            rt = _tnorm(str(r.get("書名") or ""))
            ri = normalize_isbn(str(r.get("ISBN") or ""))
            if rk and rk not in by_key:
                by_key[rk] = r
            if rt and rt not in by_title_norm:
                by_title_norm[rt] = r
            if ri and len(ri) in (10, 13) and ri not in by_isbn:
                by_isbn[ri] = r

        added = 0
        upgraded_dual = 0
        skipped = 0
        matched_titles: List[str] = []
        matched_isbns: List[str] = []
        for b in books_dicts:
            title = str(b.get("title") or "").strip()
            if not title:
                continue
            bk = str(b.get("book_key") or title).strip()
            inc_isbn = normalize_isbn(str(b.get("isbn") or ""))
            inc_mt = str(b.get("media_type") or "").strip()
            if not inc_mt:
                inc_mt = "電子書" if (b.get("is_ebook") or "[電子書]" in str(b.get("note") or "") or "bookwalker" in str(b.get("store") or "").lower()) else "實體書"
            hit = by_key.get(bk) or by_title_norm.get(_tnorm(title)) or (by_isbn.get(inc_isbn) if len(inc_isbn) in (10, 13) else None)
            if hit is not None:
                hit_title = str(hit.get("書名") or "").strip()
                hit_isbn = normalize_isbn(str(hit.get("ISBN") or ""))
                if hit_title:
                    matched_titles.append(hit_title)
                if hit_isbn:
                    matched_isbns.append(hit_isbn)
                cur_mt = str(hit.get("載體類型") or "").strip()
                if not cur_mt:
                    cur_mt = "電子書" if ("[電子書]" in str(hit.get("備註") or "") or "bookwalker" in str(hit.get("書店來源") or "").lower()) else "實體書"
                if (cur_mt == "實體書" and inc_mt == "電子書") or (cur_mt == "電子書" and inc_mt == "實體書"):
                    hit["載體類型"] = "實體+電子"
                    upgraded_dual += 1
                else:
                    skipped += 1
                # 互補空白欄位（例如 BOOK☆WALKER 書櫃＋訂單互補）
                for src_k, dst_k in (("author", "作者"), ("illustrator", "繪師"), ("publisher", "出版社"), ("publish_date", "出版日"), ("isbn", "ISBN"), ("url", "連結"), ("circle", "社團")):
                    if not str(hit.get(dst_k) or "").strip() and str(b.get(src_k) or "").strip():
                        hit[dst_k] = b[src_k]
                for src_k, dst_k in (("list_price", "定價"), ("sale_price", "優惠價")):
                    if hit.get(dst_k) in ("", None, 0) and b.get(src_k) not in ("", None, 0):
                        hit[dst_k] = b[src_k]
                continue
            rec_id = str(b.get("record_id") or "").strip() or generate_record_id()
            b["record_id"] = rec_id
            b["media_type"] = inc_mt
            ser_val = str(b.get("series_name") or b.get("系列名") or "").strip() or parse_book_title(title).series_name
            b["series_name"] = ser_val
            inc_flags = dict(b)
            if "signed_book" not in inc_flags and "簽名書" in inc_flags:
                inc_flags["signed_book"] = inc_flags.get("簽名書")
            if "completed_book" not in inc_flags and "完結" in inc_flags:
                inc_flags["completed_book"] = inc_flags.get("完結")
            flag_upd_row, _ = resolve_book_flag_updates(existing_row=None, orig_title=title, new_title=title, incoming=inc_flags, auto_lock=True)
            signed_val = flag_upd_row.get("signed_book", "")
            comp_val = flag_upd_row.get("completed_book", "")
            b["signed_book"] = signed_val
            b["completed_book"] = comp_val
            new_row = {
                "購買日期": str(b.get("purchased_date") or today_str),
                "書名": title,
                "集數": str(b.get("volume_label") or ""),
                "版本": str(b.get("edition") or "普通版"),
                "作者": str(b.get("author") or ""),
                "出版社": str(b.get("publisher") or ""),
                "出版日": str(b.get("publish_date") or ""),
                "定價": b.get("list_price") if b.get("list_price") not in (None, "") else "",
                "優惠價": b.get("sale_price") if b.get("sale_price") not in (None, "") else "",
                "書店來源": str(b.get("store") or ""),
                "連結": str(b.get("url") or ""),
                "加入日期": str(b.get("added_date") or today_str),
                "備註": str(b.get("note") or ""),
                "載體類型": inc_mt,
                "閱讀進度": str(b.get("read_status") or ""),
                "個人評分": b.get("rating", ""),
                "書櫃位置": str(b.get("location") or ""),
                "書況": str(b.get("condition") or ""),
                "借閱狀態": str(b.get("loan_status") or ""),
                "社團": str(b.get("circle") or ""),
                "ISBN": normalize_isbn(str(b.get("isbn") or "")),
                "辨識鍵": bk,
                "系統ID": rec_id,
                "系列名": ser_val,
                "簽名書": signed_val,
                "完結": comp_val,
                "繪師": str(b.get("illustrator") or b.get("繪師") or ""),
            }
            pur_rows.append(new_row)
            by_key[bk] = new_row
            by_title_norm[_tnorm(title)] = new_row
            if len(new_row["ISBN"]) in (10, 13):
                by_isbn[new_row["ISBN"]] = new_row
            added += 1
        return {
            "added": added,
            "upgraded_dual": upgraded_dual,
            "skipped": skipped,
            "matched_titles": matched_titles,
            "matched_isbns": matched_isbns,
        }

    def _local_add_wishlist_rows(
        state_obj: Dict[str, Any],
        books_dicts: List[Dict[str, Any]],
        target_sheet: str,
        today_str: str,
        force_allow_duplicates: bool = False,
    ) -> Dict[str, Any]:
        """v4.3.3：本機端鏡像 GAS `addBooksSplit_`（依實體／電子待購分流寫入並去重）。"""
        existing_by_key: Dict[str, Dict[str, Any]] = {}
        existing_by_isbn: Dict[str, Dict[str, Any]] = {}
        if not force_allow_duplicates:
            for lf in ("wishlist", "ebook_wishlist", "purchased"):
                for r in (state_obj.get(lf) or []):
                    rk = str(r.get("辨識鍵") or "").strip()
                    ri = normalize_isbn(str(r.get("ISBN") or ""))
                    if rk and rk not in existing_by_key:
                        existing_by_key[rk] = r
                    if len(ri) in (10, 13) and ri not in existing_by_isbn:
                        existing_by_isbn[ri] = r
        added = 0
        phys_added = 0
        eb_added = 0
        skipped = 0
        matched_titles: List[str] = []
        matched_isbns: List[str] = []
        for b in books_dicts:
            title = str(b.get("title") or "").strip()
            if not title:
                continue
            bk = str(b.get("book_key") or title).strip()
            inc_isbn = normalize_isbn(str(b.get("isbn") or ""))
            hit = None if force_allow_duplicates else (existing_by_key.get(bk) or (existing_by_isbn.get(inc_isbn) if len(inc_isbn) in (10, 13) else None))
            if hit is not None:
                skipped += 1
                ht = str(hit.get("書名") or "").strip()
                hi = normalize_isbn(str(hit.get("ISBN") or ""))
                if ht:
                    matched_titles.append(ht)
                if hi:
                    matched_isbns.append(hi)
                continue
            tgt = target_sheet if target_sheet in ("physical", "ebook") else str(b.get("target_sheet") or "ebook")
            if tgt not in ("physical", "ebook"):
                tgt = "ebook"
            rec_id = str(b.get("record_id") or "").strip() or generate_record_id()
            b["record_id"] = rec_id
            b["target_sheet"] = tgt
            mt = "電子書" if tgt == "ebook" else "實體書"
            b["media_type"] = mt
            ser_val = str(b.get("series_name") or b.get("系列名") or "").strip() or parse_book_title(title).series_name
            b["series_name"] = ser_val
            inc_flags = dict(b)
            if "signed_book" not in inc_flags and "簽名書" in inc_flags:
                inc_flags["signed_book"] = inc_flags.get("簽名書")
            if "completed_book" not in inc_flags and "完結" in inc_flags:
                inc_flags["completed_book"] = inc_flags.get("完結")
            flag_upd_row, _ = resolve_book_flag_updates(existing_row=None, orig_title=title, new_title=title, incoming=inc_flags, auto_lock=True)
            signed_val = flag_upd_row.get("signed_book", "")
            comp_val = flag_upd_row.get("completed_book", "")
            b["signed_book"] = signed_val
            b["completed_book"] = comp_val
            row = {
                "已購買": False,
                "書名": title,
                "集數": str(b.get("volume_label") or ""),
                "版本": str(b.get("edition") or "普通版"),
                "作者": str(b.get("author") or ""),
                "出版社": str(b.get("publisher") or ""),
                "出版日": str(b.get("publish_date") or ""),
                "定價": b.get("list_price") if b.get("list_price") not in (None, "") else "",
                "優惠價": b.get("sale_price") if b.get("sale_price") not in (None, "") else "",
                "書店來源": str(b.get("store") or ""),
                "連結": str(b.get("url") or ""),
                "加入日期": str(b.get("added_date") or today_str),
                "備註": str(b.get("note") or ""),
                "載體類型": mt,
                "閱讀進度": "",
                "個人評分": "",
                "書櫃位置": "",
                "書況": "",
                "借閱狀態": "",
                "社團": str(b.get("circle") or ""),
                "ISBN": normalize_isbn(str(b.get("isbn") or "")),
                "辨識鍵": bk,
                "系統ID": rec_id,
                "系列名": ser_val,
                "簽名書": signed_val,
                "完結": comp_val,
                "繪師": str(b.get("illustrator") or b.get("繪師") or ""),
            }
            cache_k = "ebook_wishlist" if tgt == "ebook" else "wishlist"
            state_obj.setdefault(cache_k, []).append(row)
            existing_by_key[bk] = row
            if len(row["ISBN"]) in (10, 13):
                existing_by_isbn[row["ISBN"]] = row
            added += 1
            if tgt == "ebook":
                eb_added += 1
            else:
                phys_added += 1
        return {
            "added": added,
            "physical_added": phys_added,
            "ebook_added": eb_added,
            "skipped": skipped,
            "matched_titles": matched_titles,
            "matched_isbns": matched_isbns,
        }

    def refresh_sheet_state_safe() -> Dict[str, Any]:
        gas = get_gas()
        if not gas.is_configured():
            return storage.get_kv("sheet_state", {}) or {}
        # v4.3.3 防呆補強 ①（先推再拉）：若本機 Outbox 有未送出資料，先推上雲端再拉，絕不以雲端舊狀態洗掉本機新紀錄！
        if sync_engine.has_pending() or sync_engine.is_flushing():
            fl = sync_engine.flush_before_pull_or_heavy_op(wait_timeout=8.0)
            if not fl.get("ok") or sync_engine.has_pending():
                logger.warn(
                    "SYNC",
                    "sheet.state.push_before_pull_guard",
                    f"🛡️ 先推再拉保護：本機尚有 {len(sync_engine.get_outbox())} 筆待上傳變更，暫保留本機快取不覆蓋",
                )
                return storage.get_kv("sheet_state", {}) or {}
        try:
            state = gas.get_state()
            # 二次確認：若拉取期間使用者剛好又刷入新書，絕不覆蓋本機快取！
            if sync_engine.has_pending():
                return storage.get_kv("sheet_state", {}) or {}
            return _save_sheet_state_with_meta(state)
        except Exception as exc:
            logger.warn("BOOKS", "sheet.state.fallback", f"即時讀取 Google 試算表失敗，暫改用本機快取：{exc}")
            return storage.get_kv("sheet_state", {}) or {}

    def _schedule_bg_sheet_refresh(reason: str = "legacy_fallback") -> None:
        """v5.0.12：統一透過 JobManager 排程背景雲端狀態重讀（同 lock_key 互斥防重疊）。"""
        job_manager.submit(
            kind="sheet_refresh_safe",
            label=f"背景同步雲端表單（{reason}）",
            fn=lambda _h: refresh_sheet_state_safe(),
            lock_key="sheet_refresh_safe",
            module="SYNC",
        )

    def ensure_sheet_state_fresh(max_check_age_sec: float = 30.0, force_check: bool = False) -> tuple:
        """
        v3.0.2 / v4.3.3：零背景輪詢、按需檢查雲端版本戳（sheet_revision）＋ 先推再拉防呆保護。
        - 若本機 Outbox 有待上傳資料，先推送完成再決定是否拉取；離線推送失敗時保留本機狀態不覆蓋！
        - 距上次檢查未超過 max_check_age_sec（預設 30 秒，連刷多本書零延遲）直接沿用本機快取。
        - 否則呼叫極輕量 check_revision（不讀試算表、回應 <80 bytes）：
          * 版本相同 → 0 全表下載，直接回傳本機快取。
          * 版本不同（例如剛用手機入庫或手動修改試算表）→ 立即同步最新整表並更新快取！
        回傳 (state, changed_bool, cloud_rev)
        """
        cached = storage.get_kv("sheet_state", {}) or {}
        gas = get_gas()
        if not gas.is_configured():
            return cached, False, int(cached.get("revision") or 0)
        if sync_engine.has_pending() or sync_engine.is_flushing():
            fl = sync_engine.flush_before_pull_or_heavy_op(wait_timeout=8.0)
            cached = storage.get_kv("sheet_state", {}) or {}
            if not fl.get("ok") or sync_engine.has_pending():
                return cached, False, int(cached.get("revision") or 0)
        with rev_check_lock:
            now_m = time.monotonic()
            local_rev = int(cached.get("revision") or 0)
            if not force_check and cached and (now_m - last_rev_check_ts[0]) < max_check_age_sec:
                return cached, False, local_rev
            try:
                rev_info = gas.check_revision()
                cloud_rev = int((rev_info or {}).get("revision") or 0)
                cloud_ver = str((rev_info or {}).get("version") or "").strip()
                if cloud_ver:
                    sync_engine.set_cloud_gas_version(cloud_ver, auto_flush_if_pending=True)
                    if isinstance(cached, dict):
                        cached["version"] = cloud_ver
                last_rev_check_ts[0] = time.monotonic()
                if not cached or (cloud_rev > 0 and cloud_rev != local_rev):
                    fresh = refresh_sheet_state_safe()
                    logger.info(
                        "BOOKS",
                        "sheet.revision.synced",
                        f"偵測到雲端表單已更新（v#{local_rev} → v#{cloud_rev or fresh.get('revision', '?')}），已自動同步最新書單！",
                    )
                    return fresh, True, int(fresh.get("revision") or cloud_rev)
                return cached, False, cloud_rev or local_rev
            except Exception:
                # 舊版 GAS 未實作 check_revision 或暫時離線時平滑降級沿用本機快取
                last_rev_check_ts[0] = time.monotonic()
                if not cached:
                    fresh = refresh_sheet_state_safe()
                    return fresh, True, int(fresh.get("revision") or 0)
                return cached, False, local_rev

    _TRIGGER_LABELS = {
        "manual": "手動點擊抓取",
        "startup_auto": "方案A・開啟程式自動刷新",
        "in_app_timer": "方案B・程式內建定時器",
        "win_task": "方案C・Windows 排程（--fetch-only）",
    }

    def _routing_cfg(cfg_obj: Dict[str, Any]):
        phys = cfg_obj.get("physical_publishers")
        if phys is None:
            phys = ["東立"]
        ebook = cfg_obj.get("ebook_publishers") or []
        def_t = str(cfg_obj.get("default_target_sheet") or "ebook").strip().lower()
        if def_t not in ("physical", "ebook"):
            def_t = "ebook"
        return phys, ebook, def_t

    def _build_index_for_cfg(cfg_obj: Dict[str, Any], state_obj: Dict[str, Any], legacy_obj: Optional[Dict[str, Any]] = None):
        wg_map: Dict[str, str] = {}
        try:
            from core.db.repositories.series_repo import SeriesRepository as _SRepoIdx
            for g in _SRepoIdx().list_groups_with_members():
                gname = str(g.get("group_name") or "").strip()
                if not gname:
                    continue
                for m in (g.get("members") or []):
                    m_name = str(m.get("series_name") or m.get("series_key") or "").strip()
                    if m_name:
                        wg_map[m_name] = gname
        except Exception:
            wg_map = {}
        cfg_sig = json.dumps(
            {
                "inc": bool(cfg_obj.get("include_legacy_missing_for_tracking", True)),
                "er": cfg_obj.get("extra_sheet_roles") or {},
                "st": cfg_obj.get("series_statuses") or {},
                "rv": cfg_obj.get("reviewed_series") or [],
                "wg": wg_map,
                "leg": len(legacy_obj) if isinstance(legacy_obj, dict) else 0,
            },
            sort_keys=True,
            ensure_ascii=False,
        )
        slot = f"sheet_index:{cfg_sig}"
        return get_memory_index().get_sheet_derived(
            storage._resolved_key,
            slot,
            state_obj or {},
            lambda: build_sheet_index(
                state_obj or {},
                legacy_obj,
                include_extra_for_tracking=bool(cfg_obj.get("include_legacy_missing_for_tracking", True)),
                extra_sheet_roles=cfg_obj.get("extra_sheet_roles") or {},
                series_aliases={},
                series_statuses=cfg_obj.get("series_statuses") or {},
                reviewed_series=cfg_obj.get("reviewed_series") or [],
                series_work_groups=wg_map,
            ),
        )

    def _get_series_history_targets_cached(state_obj: Dict[str, Any]) -> Dict[str, str]:
        return get_memory_index().get_sheet_derived(
            storage._resolved_key,
            "series_history_targets",
            state_obj or {},
            lambda: build_series_history_targets(state_obj or {}),
        )

    def _resolve_book_target(
        cfg_obj: Dict[str, Any],
        publisher: str,
        *,
        title: str = "",
        series_name: str = "",
        series_key: str = "",
        history_targets: Optional[Dict[str, str]] = None,
    ):
        phys, ebook, def_t = _routing_cfg(cfg_obj)
        aliases = cfg_obj.get("series_aliases") or {}
        raw_sn = series_name or (parse_book_title(title).series_name if title else "")
        s_name = resolve_series_alias(raw_sn, aliases) if raw_sn else ""
        s_key = parse_book_title(s_name).series_key if s_name else (series_key or (parse_book_title(title).series_key if title else ""))
        return classify_purchase_target(
            publisher,
            physical_publishers=phys,
            ebook_publishers=ebook,
            default_target_sheet=def_t,
            series_name=s_name,
            series_key=s_key,
            series_target_overrides=cfg_obj.get("series_target_overrides") or {},
            series_history_targets=history_targets or {},
            auto_inherit_series_target=bool(cfg_obj.get("auto_inherit_series_target", True)),
            return_reason=True,
        )

    def run_fetch_books(trigger: str = "manual") -> Dict[str, Any]:
        t_all = time.monotonic()
        trig_label = _TRIGGER_LABELS.get(trigger, trigger)
        cfg = load_config()
        scrapers = load_external_scrapers(cfg.get("enabled_scrapers"))
        categories = cfg.get("categories") or ["輕小說", "漫畫"]
        limit = int(cfg.get("limit_per_category") or 60)
        phys_pubs, ebook_pubs, def_target = _routing_cfg(cfg)

        logger.info(
            "FETCH",
            "fetch_books.start",
            f"開始抓取最新新書（觸發：{trig_label}｜分類：{'、'.join(categories)}｜上限 {limit}）",
        )

        raw_items: List[BookItem] = []
        store_reports: List[Dict[str, Any]] = []
        runnable_scrapers = []

        for sc in scrapers:
            if not sc.enabled:
                store_reports.append({
                    "store_id": sc.store_id,
                    "store_name": sc.store_name,
                    "status": "disabled",
                    "count": 0,
                    "warning": sc.load_error or "已停用",
                })
                continue
            # v4.12.2：若 Discord 速報尚未設定 Bot Token 或頻道 ID，靜默跳過不跳警示
            if sc.store_id == "discord_books":
                _dtok = str(cfg.get("discord_bot_token") or "").strip()
                _dchs = [str(x).strip() for x in (cfg.get("discord_channel_ids") or []) if str(x).strip()]
                if not _dtok or not _dchs:
                    continue
            if sc.load_error or not sc.module:
                logger.error("FETCH", f"scraper.{sc.store_id}.load_error", f"外部模組 {sc.store_name} 載入失敗", str(sc.load_error or ""))
                store_reports.append({
                    "store_id": sc.store_id,
                    "store_name": sc.store_name,
                    "status": "error",
                    "count": 0,
                    "warning": sc.load_error,
                })
                continue
            runnable_scrapers.append(sc)

        def _run_one_scraper(sc_obj):
            t_sc = time.monotonic()
            try:
                res = sc_obj.module.fetch_new_books(
                    categories=categories,
                    limit_per_category=limit,
                    config=cfg,
                )
                if isinstance(res, dict):
                    books_raw = res.get("books") or []
                    warn = res.get("warning") or ""
                else:
                    books_raw = res or []
                    warn = ""
                parsed_list = [
                    BookItem.from_raw(
                        b,
                        default_store=sc_obj.store_name,
                        physical_publishers=phys_pubs,
                        ebook_publishers=ebook_pubs,
                        default_target_sheet=def_target,
                    )
                    for b in books_raw
                ]
                return sc_obj, parsed_list, warn, time.monotonic() - t_sc, None, ""
            except Exception as exc:
                return sc_obj, [], "", time.monotonic() - t_sc, exc, traceback.format_exc()

        # v3.0.0：多執行緒並行抓取 9 大書源（限流 max_workers=5 + 單家逾時保護 45s，總耗時壓縮至 ~10-12 秒）
        if runnable_scrapers:
            with ThreadPoolExecutor(max_workers=min(5, len(runnable_scrapers))) as ex:
                fut_map = {ex.submit(_run_one_scraper, sc): sc for sc in runnable_scrapers}
                results_by_id: Dict[str, Any] = {}
                for fut in as_completed(fut_map):
                    sc_ref = fut_map[fut]
                    try:
                        results_by_id[sc_ref.store_id] = fut.result(timeout=60)
                    except Exception as exc:
                        results_by_id[sc_ref.store_id] = (sc_ref, [], "", 60.0, exc, "")

            for sc in runnable_scrapers:
                sc_obj, parsed_list, warn, dt_sc, err, tb_txt = results_by_id.get(
                    sc.store_id, (sc, [], "", 0.0, RuntimeError("未知執行錯誤"), "")
                )
                if err is not None:
                    logger.error(
                        "FETCH",
                        f"scraper.{sc_obj.store_id}.error",
                        f"{sc_obj.store_name} 執行模組發生例外（{dt_sc:.1f}s）：{err}",
                        tb_txt,
                    )
                    store_reports.append({
                        "store_id": sc_obj.store_id,
                        "store_name": sc_obj.store_name,
                        "status": "error",
                        "count": 0,
                        "warning": f"執行模組時發生錯誤：{err}",
                    })
                    if sc_obj.store_id != "books":
                        storage.record_scraper_health(sc_obj.store_id, sc_obj.store_name, "error", 0, dt_sc, str(err))
                else:
                    raw_items.extend(parsed_list)
                    if warn:
                        logger.warn(
                            "FETCH",
                            f"scraper.{sc_obj.store_id}.warn",
                            f"{sc_obj.store_name} 抓取完成：{len(parsed_list)} 筆（{dt_sc:.1f}s，含提示）",
                            warn,
                        )
                    else:
                        logger.info(
                            "FETCH",
                            f"scraper.{sc_obj.store_id}.ok",
                            f"{sc_obj.store_name} 抓取成功：{len(parsed_list)} 筆（{dt_sc:.1f}s）",
                        )
                    store_reports.append({
                        "store_id": sc_obj.store_id,
                        "store_name": sc_obj.store_name,
                        "status": "warning" if warn else "ok",
                        "count": len(parsed_list),
                        "warning": warn,
                    })
                    if sc_obj.store_id != "books":
                        storage.record_scraper_health(
                            sc_obj.store_id, sc_obj.store_name, "warning" if warn else "ok", len(parsed_list), dt_sc, warn
                        )

        # 若有從 Discord 速報讀取的博客來書籍，先透過誠品／金石堂快取反查補上 ISBN 與日文原名（保留博客來原連結與優惠價）
        discord_need_isbn = 0
        discord_got_isbn = 0
        for item in raw_items:
            if item.from_discord and not item.isbn:
                discord_need_isbn += 1
                try:
                    enrich_single_book(
                        item,
                        scrapers,
                        storage,
                        use_cache=True,
                        physical_publishers=phys_pubs,
                        require_isbn=True,
                        weights=cfg.get("enrich_weights"),
                        config=cfg,
                        preserve_primary_store=True,
                    )
                    if item.isbn:
                        discord_got_isbn += 1
                except Exception as exc:
                    logger.warn("FETCH", "discord.isbn_enrich.error", f"補查《{item.title[:28]}》ISBN 失敗：{exc}")
        if discord_need_isbn > 0:
            logger.info("FETCH", "discord.isbn_enrich.done", f"Discord 博客來新書跨店反查 ISBN：{discord_got_isbn}/{discord_need_isbn} 本成功補齊")

        # v4.0.0 / v4.12.2 單店失敗保留舊快取 ＋ 博客來多來源（直爬／Discord 速報／瀏覽器套件）合併為單一書源
        prev_latest = storage.get_kv("latest_fetch") or {}
        prev_books = list(prev_latest.get("books") or [])
        ext_books_meta = storage.get_kv("ext_books_sync_meta") or {}
        ext_books_count = int(ext_books_meta.get("count") or 0)
        ext_books_at = str(ext_books_meta.get("synced_at") or "").strip()
        ext_books_recent = False
        if ext_books_at and ext_books_count > 0:
            try:
                dt_ext = datetime.strptime(ext_books_at[:19], "%Y-%m-%d %H:%M:%S")
                ext_books_recent = (datetime.now() - dt_ext).total_seconds() <= 72 * 3600
            except Exception:
                ext_books_recent = False

        # 先把上一次瀏覽器套件同步到的博客來新書（72 小時內）一併併入，確保新書列表不會被重抓洗掉
        if prev_books:
            prev_books_bkl = [b for b in prev_books if str(b.get("store") or "") == "博客來"]
            cur_bkl_count = sum(1 for x in raw_items if x.store == "博客來")
            if prev_books_bkl and (ext_books_recent or cur_bkl_count == 0):
                raw_items.extend(
                    BookItem.from_raw(
                        b,
                        default_store="博客來",
                        physical_publishers=phys_pubs,
                        ebook_publishers=ebook_pubs,
                        default_target_sheet=def_target,
                    )
                    for b in prev_books_bkl
                )

        # 合併 store_reports 中的 books 與 discord_books 為單一「博客來」書源：任一管道（直爬／Discord／套件）有資料即綠燈！
        bkl_reps = [r for r in store_reports if r.get("store_id") in ("books", "discord_books")]
        non_bkl_reps = [r for r in store_reports if r.get("store_id") not in ("books", "discord_books")]
        if bkl_reps:
            direct_rep = next((r for r in bkl_reps if r.get("store_id") == "books"), None)
            discord_rep = next((r for r in bkl_reps if r.get("store_id") == "discord_books"), None)
            direct_cnt = int((direct_rep or {}).get("count") or 0)
            discord_cnt = int((discord_rep or {}).get("count") or 0)
            total_bkl_raw = sum(1 for x in raw_items if x.store == "博客來")
            sources_used: List[str] = []
            if direct_cnt > 0:
                sources_used.append(f"直爬 {direct_cnt}")
            if discord_cnt > 0:
                sources_used.append(f"Discord 速報 {discord_cnt}")
            if ext_books_recent:
                sources_used.append(f"瀏覽器套件 {ext_books_count}")
            if sources_used or total_bkl_raw > 0:
                desc_note = "＋".join(sources_used) if sources_used else f"沿用近期同步 {total_bkl_raw} 筆"
                merged_bkl = {
                    "store_id": "books",
                    "store_name": "博客來",
                    "status": "ok",
                    "count": max(total_bkl_raw, direct_cnt + discord_cnt),
                    "warning": f"已整合：{desc_note}",
                }
            elif direct_rep and direct_rep.get("status") == "disabled" and (not discord_rep or discord_rep.get("status") == "disabled"):
                merged_bkl = direct_rep
            else:
                merged_bkl = direct_rep or discord_rep
            store_reports = [merged_bkl] + non_bkl_reps

        if prev_books:
            failed_store_names = {
                r["store_name"]
                for r in store_reports
                if r.get("store_name") != "博客來" and (r.get("status") == "error" or (r.get("status") != "disabled" and int(r.get("count") or 0) == 0))
            }
            if failed_store_names:
                fallback_items = [
                    BookItem.from_raw(
                        b,
                        default_store=str(b.get("store") or ""),
                        physical_publishers=phys_pubs,
                        ebook_publishers=ebook_pubs,
                        default_target_sheet=def_target,
                    )
                    for b in prev_books
                    if str(b.get("store") or "") in failed_store_names
                ]
                if fallback_items:
                    raw_items.extend(fallback_items)
                    for rep in store_reports:
                        if rep.get("store_name") in failed_store_names:
                            prev_cnt = sum(1 for x in fallback_items if x.store == rep["store_name"])
                            if prev_cnt > 0:
                                rep["warning"] = (
                                    (rep.get("warning") or "本次未抓到新資料")
                                    + f"（已沿用上次離線快取 {prev_cnt} 筆）"
                                )
                    logger.warn(
                        "FETCH",
                        "fetch_books.store_fallback",
                        f"部分書店本次異常／0 筆，已自動沿用上次本機離線快取 {len(fallback_items)} 筆以免新書頁消失",
                    )

        deduped = deduplicate_books(
            raw_items,
            store_priority=cfg.get("store_priority"),
            exclude_ebooks=True,
            physical_publishers=phys_pubs,
            ebook_publishers=ebook_pubs,
            default_target_sheet=def_target,
            dedup_priority=cfg.get("dedup_priority"),
        )
        logger.info("FETCH", "fetch_books.dedup", f"三層去重合併完成：原始 {len(raw_items)} 筆 → 去重 {len(deduped)} 筆")

        # 四層封面補圖（對缺封面／restricted.jpg 書籍用誠品日文原名補日版封面，含本機快取）
        t_cov = time.monotonic()
        try:
            cov_stats = resolve_missing_covers(deduped, scrapers, config=cfg) or {}
            logger.info(
                "MEDIA",
                "cover_resolver.done",
                f"四層封面補圖完成（{time.monotonic() - t_cov:.1f}s）",
                json.dumps(cov_stats, ensure_ascii=False) if isinstance(cov_stats, dict) and cov_stats else "",
            )
        except Exception as exc:
            logger.warn("MEDIA", "cover_resolver.error", f"封面補圖過程發生異常（不影響書單）：{exc}", traceback.format_exc())

        # 比對試算表狀態（先用同系列推斷補齊如金石堂缺出版社的新書，再重算實體／電子書分流與追蹤續集）
        state = refresh_sheet_state_safe()
        legacy_cache = storage.get_kv("legacy_data")
        series_pub_map = build_series_publisher_map(state, legacy_cache, extra_books=deduped)
        apply_series_publisher_inference(
            deduped,
            series_pub_map,
            physical_publishers=phys_pubs,
            ebook_publishers=ebook_pubs,
            default_target_sheet=def_target,
        )

        index = _build_index_for_cfg(cfg, state, legacy_cache)
        annotated = annotate_new_books(deduped, index)
        books_dicts = [b.to_dict() for b in annotated]
        series_history_targets = build_series_history_targets(state)
        vip_cfg = cfg.get("vip_watch") or {}
        bl_cfg = cfg.get("blacklist") or {}
        creator_circle_idx = build_creator_circle_index(cfg.get("doujin_circles") or [])
        for bd in books_dicts:
            tgt, tgt_src = _resolve_book_target(
                cfg,
                bd.get("publisher", ""),
                title=bd.get("title", ""),
                series_name=bd.get("series_name", ""),
                series_key=bd.get("series_key", ""),
                history_targets=series_history_targets,
            )
            bd["target_sheet"] = tgt
            bd["target_source"] = tgt_src
            linked_c = find_linked_circles_for_book(bd, creator_circle_idx)
            bd["linked_circles"] = [c["circle_name"] for c in linked_c]
            bd["is_linked_illustrator"] = bool(linked_c)
            is_vip, vip_reasons = match_vip_watch(bd, vip_cfg)
            is_bl, bl_reasons = match_blacklist(
                bd,
                bl_cfg,
                exempt_genre=bool(is_vip or bd.get("is_tracked") or linked_c),
            )
            bd["is_vip"] = is_vip
            bd["vip_reasons"] = vip_reasons
            bd["is_blacklisted"] = is_bl
            bd["blacklist_reasons"] = bl_reasons

        tracked_new_hits = [
            bd for bd in books_dicts
            if bd.get("is_tracked") and not bd.get("is_blacklisted") and not bd.get("already_in_sheet")
        ]
        vip_new_hits = [
            bd for bd in books_dicts
            if bd.get("is_vip") and not bd.get("is_blacklisted") and not bd.get("already_in_sheet")
        ]

        zero_wipe_protected = False
        if len(books_dicts) == 0 and prev_books:
            # v4.0.0 零筆防洗白：全站皆失敗／無網時絕不洗白舊快取
            books_dicts = prev_books
            zero_wipe_protected = True
            logger.warn(
                "FETCH",
                "fetch_books.zero_wipe_guard",
                f"本次抓取結果為 0 筆（可能離線或電腦剛喚醒），已自動保留先前快取 {len(prev_books)} 本新書不覆蓋！",
            )

        payload = {
            "fetched_at": prev_latest.get("fetched_at") if zero_wipe_protected else datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "books": books_dicts,
            "reports": store_reports,
            "raw_count": len(raw_items),
            "deduped_count": len(books_dicts),
            "trigger": trigger,
            "zero_wipe_protected": zero_wipe_protected,
        }
        storage.set_kv("latest_fetch", payload)
        # v4.0.0：背景壓縮保存新書永久封面至 data/covers/ 並同步特別關注／追蹤新書至手機端
        if books_dicts and not zero_wipe_protected:
            _cache_newbook_covers_async(books_dicts)
            _sync_mobile_newbooks_async(books_dicts, cfg, state)
        # v4.0.0：自動刷新後溫和觸發每日滴灌補舊書（每日 1 次，經由 JobManager 背景執行不阻塞）
        if trigger in ("startup_auto", "in_app_timer", "win_task") and (cfg.get("drip_backfill") or {}).get("enabled", True):
            job_manager.submit(
                kind="daily_drip_backfill",
                label="每日商業書滴灌補封面",
                fn=lambda _h: run_daily_drip_backfill(force=False),
                lock_key="drip_backfill",
                module="MEDIA",
            )
        summary_lines = [f"{r['store_name']}: {r['count']}筆({r['status']})" for r in store_reports]
        logger.success(
            "FETCH",
            "fetch_books.done",
            f"新書抓取流程完成（{trig_label}）：去重 {len(books_dicts)} 本（特別關注未入表 {len(vip_new_hits)} 本／追蹤續集未入表 {len(tracked_new_hits)} 本），總耗時 {time.monotonic() - t_all:.1f}s",
            " ｜ ".join(summary_lines),
        )

        # 主動通知（v3.0.3 修正欄位名並加入每書去重防洗版，且特別關注與追蹤續集兩者不再互吃！）
        ncfg = cfg.get("notifications") or {}
        if trigger != "manual":
            today_str = datetime.now().strftime("%Y-%m-%d")
            cutoff_ord = datetime.now().toordinal() - 14
            raw_sent = storage.get_kv("notified_newbook_keys", {}) or {}
            sent_nb: Dict[str, str] = {}
            for k, d_str in raw_sent.items():
                try:
                    if datetime.strptime(str(d_str)[:10], "%Y-%m-%d").toordinal() >= cutoff_ord:
                        sent_nb[k] = str(d_str)[:10]
                except Exception:
                    pass

            fresh_vip = [b for b in vip_new_hits if f"vip::{b.get('book_key') or b.get('title')}" not in sent_nb]
            fresh_trk = [b for b in tracked_new_hits if not b.get("is_vip") and f"trk::{b.get('book_key') or b.get('title')}" not in sent_nb]
            sent_changed = False

            if ncfg.get("notify_on_vip", True) and fresh_vip:
                sample = "、".join(b["title"][:28] for b in fresh_vip[:5])
                dispatch_notification(
                    cfg,
                    f"👑 發現 {len(fresh_vip)} 本特別關注新書！",
                    f"{sample}{'…' if len(fresh_vip) > 5 else ''}\n（來源：{trig_label}）",
                    color=0xF59E0B,
                )
                for b in fresh_vip:
                    sent_nb[f"vip::{b.get('book_key') or b.get('title')}"] = today_str
                sent_changed = True

            if ncfg.get("notify_on_tracked", True) and fresh_trk:
                sample_t = "、".join(b["title"][:28] for b in fresh_trk[:6])
                dispatch_notification(
                    cfg,
                    f"💜 發現 {len(fresh_trk)} 本追蹤系列續集新書！",
                    f"{sample_t}{'…' if len(fresh_trk) > 6 else ''}\n（來源：{trig_label}，共去重 {len(books_dicts)} 本最新書目）",
                    color=0x8B5CF6,
                )
                for b in fresh_trk:
                    sent_nb[f"trk::{b.get('book_key') or b.get('title')}"] = today_str
                sent_changed = True

            if sent_changed:
                storage.set_kv("notified_newbook_keys", sent_nb)
        if ncfg.get("notify_on_scraper_fail", True):
            health = storage.get_scraper_health()
            broken = [
                f"{v.get('store_name')}（連續 {v.get('consecutive_failures')} 次異常）"
                for v in health.values()
                if int(v.get("consecutive_failures") or 0) >= 2
            ]
            if broken:
                dispatch_notification(
                    cfg,
                    "⚠️ 書店爬蟲連續異常警示（疑似網站改版）",
                    "、".join(broken) + "，請至「執行紀錄 LOG」檢視詳情。",
                    color=0xEF4444,
                )
        try:
            check_and_dispatch_release_countdown(force_send=False)
        except Exception:
            pass
        return payload

    def check_and_dispatch_release_countdown(force_send: bool = False) -> Dict[str, Any]:
        """
        檢查今日／未來 N 天即將發售的待購與特別關注／追蹤書籍，
        透過「獨立發售倒數 Discord Webhook（release_discord_webhook_url）」與桌面通知主動提醒，
        並以 SQLite KV 每日去重避免重複洗版！
        """
        cfg = load_config()
        ncfg = cfg.get("notifications") or {}
        if not force_send and not ncfg.get("notify_release_countdown", True):
            return {"ok": True, "notified": 0, "skipped": True, "reason": "disabled"}

        days_ahead = max(0, min(int(ncfg.get("release_countdown_days", 1)), 14))
        state = storage.get_kv("sheet_state", {}) or {}
        latest = storage.get_kv("latest_fetch", {}) or {}
        upcoming = compute_upcoming_releases(
            state,
            latest.get("books") or [],
            days_ahead=days_ahead,
            vip_cfg=cfg.get("vip_watch"),
        )
        if not upcoming:
            return {"ok": True, "notified": 0, "items": []}

        today_str = datetime.now().strftime("%Y-%m-%d")
        sent_map: Dict[str, str] = storage.get_kv("release_notified_keys", {}) or {}
        # 清理 14 天以前的去重紀錄
        cutoff = datetime.now().toordinal() - 14
        cleaned_map: Dict[str, str] = {}
        for k, d_str in sent_map.items():
            try:
                if datetime.strptime(d_str[:10], "%Y-%m-%d").toordinal() >= cutoff:
                    cleaned_map[k] = d_str
            except Exception:
                pass

        to_notify: List[Dict[str, Any]] = []
        for it in upcoming:
            dedup_key = f"{today_str}::{it['book_key']}::d{it['days_left']}"
            if force_send or dedup_key not in cleaned_map:
                to_notify.append(it)
                cleaned_map[dedup_key] = today_str

        if not to_notify:
            return {"ok": True, "notified": 0, "items": [], "already_notified": True}

        lines: List[str] = []
        for it in to_notify[:15]:
            vip_tag = "👑 " if it.get("is_vip") else ""
            price_str = f"｜${it['price']}" if it.get("price") else ""
            lines.append(
                f"• **{it['days_label']}**（{it['publish_date']}）{vip_tag}《{it['title']}》"
                f"〔{it.get('publisher') or '未標示'}／{it.get('edition')}{price_str}｜{it.get('source_label')}〕"
            )
        if len(to_notify) > 15:
            lines.append(f"…以及其他 {len(to_notify) - 15} 本即將發售，請開啟 BookTracker 檢視完整清單！")

        title_msg = f"📅 發售日倒數提醒：近期有 {len(to_notify)} 本關注／待購新書即將發售！"
        res = dispatch_release_countdown_notification(
            cfg,
            title_msg,
            "\n".join(lines),
            color=0xF59E0B,
            force_test=force_send,
        )
        storage.set_kv("release_notified_keys", cleaned_map)
        return {"ok": True, "notified": len(to_notify), "items": to_notify, "dispatch": res}

    def _score_candidate_completeness(c: Dict[str, Any]) -> Dict[str, Any]:
        """計算單筆書目候選的 7 項核心欄位完整度（供使用者跨書店比對資料量）。"""
        checks = [
            ("封面", bool(c.get("image_url"))),
            ("作者", bool(str(c.get("author") or "").strip())),
            ("出版社", bool(str(c.get("publisher") or "").strip())),
            ("出版日", bool(str(c.get("publish_date") or "").strip())),
            ("定價", bool(c.get("list_price"))),
            ("優惠價", bool(c.get("sale_price"))),
            ("ISBN", bool(normalize_isbn(str(c.get("isbn") or "")))),
        ]
        filled = [name for name, ok in checks if ok]
        missing = [name for name, ok in checks if not ok]
        c["completeness_score"] = len(filled)
        c["completeness_max"] = len(checks)
        c["filled_fields"] = filled
        c["missing_fields"] = missing
        return c

    def _search_openbd(isbn_str: str, phys_pubs_local: List[str]) -> List[Dict[str, Any]]:
        """查詢日本官方 openBD 書目 API（支援 9784 開頭日文原版漫畫／輕小說）。"""
        norm = normalize_isbn(isbn_str)
        if not norm or not (norm.startswith("9784") or norm.startswith("9794") or (len(norm) == 10 and norm.startswith("4"))):
            return []
        try:
            resp = requests.get("https://api.openbd.jp/v1/get", params={"isbn": norm}, timeout=6)
            if resp.status_code != 200:
                return []
            arr = resp.json() or []
            out: List[Dict[str, Any]] = []
            for entry in arr:
                if not isinstance(entry, dict):
                    continue
                sm = entry.get("summary") or {}
                title = str(sm.get("title") or "").strip()
                if not title:
                    continue
                vol = str(sm.get("volume") or "").strip()
                if vol and vol not in title:
                    title = f"{title} ({vol})"
                pubdate = str(sm.get("pubdate") or "").strip()
                if len(pubdate) == 8 and pubdate.isdigit():
                    pubdate = f"{pubdate[:4]}-{pubdate[4:6]}-{pubdate[6:8]}"
                elif len(pubdate) == 6 and pubdate.isdigit():
                    pubdate = f"{pubdate[:4]}-{pubdate[4:6]}"
                lp = None
                try:
                    prices = (
                        ((entry.get("onix") or {}).get("ProductSupply") or {}).get("SupplyDetail") or {}
                    ).get("Price") or []
                    for p in prices:
                        amt = p.get("PriceAmount")
                        if amt:
                            lp = int(float(amt))
                            break
                except Exception:
                    pass
                item = BookItem.from_raw(
                    {
                        "title": title,
                        "author": str(sm.get("author") or "").strip(),
                        "publisher": str(sm.get("publisher") or "").strip(),
                        "publish_date": pubdate,
                        "list_price": lp,
                        "sale_price": lp,
                        "store": "openBD(日本)",
                        "url": f"https://www.hanmoto.com/bd/isbn/{norm}",
                        "image_url": str(sm.get("cover") or "").strip(),
                        "isbn": normalize_isbn(str(sm.get("isbn") or norm)),
                    },
                    default_store="openBD(日本)",
                    physical_publishers=phys_pubs_local,
                )
                out.append(item.to_dict())
            return out
        except Exception:
            return []

    def _norm_fuzzy_text(text: str) -> str:
        s = unicodedata.normalize("NFKC", str(text or "")).lower()
        return re.sub(r"[\s\-_:：～~・．.、，,！!？?（）()\[\]【】〈〉《》「」『』/\\]+", " ", s).strip()

    def _fuzzy_match_score(query: str, target_text: str) -> float:
        """多層次模糊比對評分（0~100）：支援全半形忽略、空白跳字拆詞、順序跳字子序列與 1~2 字錯漏容錯。"""
        qn = _norm_fuzzy_text(query)
        tn = _norm_fuzzy_text(target_text)
        if not qn or not tn:
            return 0.0
        q_dense = qn.replace(" ", "")
        t_dense = tn.replace(" ", "")
        if not q_dense or not t_dense:
            return 0.0

        # 1. 完全連續子字串（最高分）
        if q_dense in t_dense:
            return 100.0 if q_dense == t_dense else 95.0

        # 2. 空白拆詞：所有詞段皆出現於書名／作者／出版社內（不需連續）
        tokens = [tk for tk in qn.split(" ") if tk]
        if len(tokens) >= 2:
            hit_cnt = sum(1 for tk in tokens if tk in t_dense)
            if hit_cnt == len(tokens):
                return 88.0
            if hit_cnt > 0 and hit_cnt >= len(tokens) - 1 and len(tokens) >= 3:
                return 68.0

        # 3. 順序跳字子序列（例如「不時俄語遮羞」命中「不時輕聲地以俄語遮羞的鄰座艾莉同學」）
        if len(q_dense) >= 2:
            ti = 0
            matched = 0
            for ch in q_dense:
                pos = t_dense.find(ch, ti)
                if pos >= 0:
                    matched += 1
                    ti = pos + 1
            if matched == len(q_dense):
                return 78.0
            if len(q_dense) >= 4 and (matched / len(q_dense)) >= 0.78:
                return 62.0

        # 4. 2-gram 重疊 + SequenceMatcher 錯字容錯（限 3 字以上避免過寬雜訊）
        if len(q_dense) >= 3:
            q_bi = {q_dense[i:i + 2] for i in range(len(q_dense) - 1)}
            t_bi = {t_dense[i:i + 2] for i in range(len(t_dense) - 1)}
            if q_bi and t_bi:
                bi_ratio = len(q_bi & t_bi) / len(q_bi)
                if bi_ratio >= 0.5:
                    return 52.0 + bi_ratio * 24.0
            seq_r = difflib.SequenceMatcher(None, q_dense, t_dense).ratio()
            if seq_r >= 0.55:
                return seq_r * 75.0
        return 0.0

    def _build_fuzzy_fallback_queries(q: str) -> List[str]:
        """當原始搜尋詞太長或夾帶會場／版本雜訊導致線上 0 筆時，產生逐步放寬的降級關鍵字清單。"""
        base = unicodedata.normalize("NFKC", str(q or "")).strip()
        if not base:
            return []
        out: List[str] = []

        def _add(s: str):
            s2 = re.sub(r"\s+", " ", s).strip()
            if len(s2) >= 2 and s2 != base and s2 not in out:
                out.append(s2)

        # 1. 移除括號與會場／限定版字樣
        no_ed = re.sub(
            r"(會場限定版|首刷限定版|首刷特裝版|首刷附錄版|特裝版|限定版|普通版|愛藏版|同人誌|電子書|漫博|動漫節|國際書展|哈密瓜書店|虎之穴|買動漫)",
            " ",
            base,
        )
        no_ed = re.sub(r"[\(\)（）\[\]【】〈〉《》「」『』:：～~・]+", " ", no_ed)
        _add(no_ed)

        # 2. 移除集數（第N集 / 尾端數字）只留純書名核心
        no_vol = re.sub(r"(?:第\s*\d+(?:\.\d+)?\s*[集卷冊話]?|\b0*\d{1,3}(?:\.\d+)?\b|全)", " ", no_ed)
        _add(no_vol)

        # 3. 若有多個空白拆詞，取最長詞段（例如「魔女 旅途」-> 單搜「魔女」或「旅途」再於回傳做篩選）
        parts = [p for p in re.split(r"\s+", no_vol.strip()) if len(p) >= 2]
        if len(parts) >= 2:
            parts.sort(key=len, reverse=True)
            _add(parts[0])
        elif len(no_vol.strip()) >= 8:
            # 超長書名截前 6 字當寬鬆關鍵字
            _add(no_vol.strip()[:6])

        return out[:3]

    def _search_local_books_cache(q: str, q_digits: str, phys_pubs_local: List[str]) -> List[Dict[str, Any]]:
        """模糊搜尋本機最新抓取的博客來（Discord 速報）與各店新書快取（免爬蟲 Cloudflare、零延遲）。"""
        latest = storage.get_kv("latest_fetch") or {}
        books = latest.get("books") or []
        scored: List[tuple] = []
        seen = set()
        for b in books:
            st_name = str(b.get("store") or "")
            if not (b.get("from_discord") or "博客來" in st_name):
                continue
            t = str(b.get("title") or "")
            au = str(b.get("author") or "")
            pub = str(b.get("publisher") or "")
            bi = normalize_isbn(str(b.get("isbn") or ""))
            sc = 100.0 if (q_digits and bi and q_digits == bi) else _fuzzy_match_score(q, f"{t} {au} {pub}")
            if sc < 50.0:
                continue
            dk = (bi or t.lower())
            if dk in seen:
                continue
            seen.add(dk)
            cp = dict(b)
            cp["store"] = "博客來(快取)"
            cp["_match_score"] = sc
            scored.append((sc, cp))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [x[1] for x in scored[:6]]

    def _search_my_sheet_series(q: str, q_digits: str, phys_pubs_local: List[str]) -> List[Dict[str, Any]]:
        """模糊搜尋使用者現有 Google 試算表快取中的同系列書籍，自動推算最高集數 +1 供會場續集快速繼承。"""
        st = storage.get_kv("sheet_state") or {}
        if not str(q or "").strip():
            return []
        by_series: Dict[str, Dict[str, Any]] = {}
        all_rows = (
            list(st.get("purchased") or [])
            + list(st.get("wishlist") or [])
            + list(st.get("ebook_wishlist") or [])
        )
        for r in all_rows:
            title = str(r.get("書名") or "").strip()
            if not title:
                continue
            author = str(r.get("作者") or "").strip()
            pub = str(r.get("出版社") or "").strip()
            r_isbn = normalize_isbn(str(r.get("ISBN") or ""))
            sc = 100.0 if (q_digits and r_isbn == q_digits) else _fuzzy_match_score(q, f"{title} {author} {pub}")
            if sc < 50.0:
                continue
            parsed = parse_book_title(title)
            sk = parsed.series_key or title.lower()
            cur_v = parsed.volume_num or 0.0
            if not cur_v:
                try:
                    cur_v = float(str(r.get("集數") or "").strip())
                except ValueError:
                    cur_v = 0.0
            ex = by_series.get(sk)
            if not ex or cur_v >= ex["max_vol"]:
                by_series[sk] = {
                    "series_name": parsed.series_name or title,
                    "max_vol": cur_v,
                    "author": author or (ex["author"] if ex else ""),
                    "publisher": normalize_publisher(pub) or (ex["publisher"] if ex else ""),
                    "list_price": r.get("定價") or (ex["list_price"] if ex else None),
                    "sale_price": r.get("優惠價") or (ex["sale_price"] if ex else None),
                    "sample_title": title,
                    "score": max(sc, ex["score"] if ex else 0.0),
                }
            else:
                ex["score"] = max(sc, ex["score"])
                if not ex["author"] and author:
                    ex["author"] = author
                if not ex["publisher"] and pub:
                    ex["publisher"] = normalize_publisher(pub)
                if not ex["list_price"] and r.get("定價"):
                    ex["list_price"] = r.get("定價")

        ranked_series = sorted(by_series.values(), key=lambda x: x["score"], reverse=True)[:5]
        out: List[Dict[str, Any]] = []
        for info in ranked_series:
            next_vol = int(info["max_vol"] + 1) if info["max_vol"] > 0 else 1
            next_vol_str = str(next_vol)
            sug_title = f"{info['series_name']}({next_vol_str.zfill(2) if next_vol < 10 else next_vol_str})"
            item = BookItem.from_raw(
                {
                    "title": sug_title,
                    "author": info["author"],
                    "publisher": info["publisher"],
                    "list_price": info["list_price"],
                    "sale_price": info["sale_price"],
                    "store": "我的書單(同系列+1)",
                    "note": f"由現有系列「{info['series_name']}」（最高第 {int(info['max_vol']) if info['max_vol'] else '?'} 集）繼承",
                },
                default_store="我的書單(同系列+1)",
                physical_publishers=phys_pubs_local,
            )
            d = item.to_dict()
            d["volume_label"] = next_vol_str
            d["is_series_template"] = True
            d["_match_score"] = info["score"]
            d["template_hint"] = f"現有最高第 {int(info['max_vol']) if info['max_vol'] else 0} 集 → 自動建議第 {next_vol_str} 集"
            out.append(d)
        return out

    def lookup_barcode_online(
        query_str: str,
        original_isbn: str,
        cfg_obj: Dict[str, Any],
        compare_all: bool = False,
    ) -> Dict[str, Any]:
        """多源並行模糊反查書目（誠品・金石堂・博客來快取・Google Books・openBD 日本・我的書單），保留各店獨立卡片供資料量比對。"""
        q = str(query_str or "").strip()
        norm_isbn = normalize_isbn(original_isbn or "")
        q_digits = normalize_isbn(q)
        is_isbn_query = bool(q_digits) and (q_digits == re.sub(r"[^0-9Xx]", "", q).upper())
        phys_pubs_local = cfg_obj.get("physical_publishers") or ["東立"]
        priority = cfg_obj.get("store_priority") or ["誠品線上", "博客來", "金石堂"]
        fallback_qs = [] if is_isbn_query else _build_fuzzy_fallback_queries(q)

        scrapers = load_external_scrapers(cfg_obj.get("enabled_scrapers"))
        per_source_results: Dict[str, List[Dict[str, Any]]] = {}
        sources_tried: List[str] = []

        def _run_scraper(sc_obj: Any) -> tuple:
            hits_out: List[Dict[str, Any]] = []
            search_fn = getattr(sc_obj.module, "search_book", None) or getattr(sc_obj.module, "search_by_keyword", None)
            if not callable(search_fn):
                return (sc_obj.store_name, hits_out)
            try:
                queries_to_try = [q] + fallback_qs
                hits: List[Dict[str, Any]] = []
                for try_q in queries_to_try:
                    if not try_q:
                        continue
                    try:
                        hits = search_fn(try_q, limit=6) or []
                    except TypeError:
                        hits = search_fn(try_q) or []
                    if hits:
                        break
                for h in hits[:6]:
                    if not h or not h.get("title"):
                        continue
                    item = BookItem.from_raw(h, default_store=sc_obj.store_name, physical_publishers=phys_pubs_local)
                    d = item.to_dict()
                    if is_isbn_query and norm_isbn and not d.get("isbn"):
                        d["isbn"] = norm_isbn
                    hits_out.append(d)
            except Exception:
                pass
            return (sc_obj.store_name, hits_out)

        def _run_google_books() -> tuple:
            hits_out: List[Dict[str, Any]] = []
            try:
                gb_queries = (
                    [f"isbn:{q_digits or norm_isbn}", q_digits or norm_isbn]
                    if (is_isbn_query and (q_digits or norm_isbn))
                    else ([q] + fallback_qs[:2])
                )
                items_found = []
                gb_key = str(cfg_obj.get("google_books_api_key") or "").strip()
                for gb_q in gb_queries:
                    if not gb_q:
                        continue
                    params_gb: Dict[str, Any] = {"q": gb_q, "maxResults": 5, "printType": "books"}
                    if gb_key:
                        params_gb["key"] = gb_key
                    resp = requests.get(
                        "https://www.googleapis.com/books/v1/volumes",
                        params=params_gb,
                        timeout=7,
                    )
                    if resp.status_code == 200:
                        j = resp.json() or {}
                        items_found = j.get("items") or []
                        if items_found:
                            break
                for vol in items_found[:5]:
                    vi = vol.get("volumeInfo") or {}
                    t_main = str(vi.get("title") or "").strip()
                    t_sub = str(vi.get("subtitle") or "").strip()
                    full_title = f"{t_main}：{t_sub}" if (t_main and t_sub and t_sub not in t_main) else t_main
                    if not full_title:
                        continue
                    authors = " / ".join(str(a).strip() for a in (vi.get("authors") or []) if a)
                    pub = str(vi.get("publisher") or "").strip()
                    pub_date = str(vi.get("publishedDate") or "").strip()
                    img_links = vi.get("imageLinks") or {}
                    img_url = str(img_links.get("thumbnail") or img_links.get("smallThumbnail") or "").strip()
                    if img_url.startswith("http://"):
                        img_url = "https://" + img_url[7:]
                    gb_isbn = ""
                    for ident in (vi.get("industryIdentifiers") or []):
                        if ident.get("type") == "ISBN_13":
                            gb_isbn = normalize_isbn(str(ident.get("identifier") or ""))
                            break
                    if not gb_isbn and is_isbn_query:
                        gb_isbn = q_digits or norm_isbn
                    si = vol.get("saleInfo") or {}
                    lp = (si.get("listPrice") or {}).get("amount")
                    sp = (si.get("retailPrice") or {}).get("amount")
                    item = BookItem.from_raw(
                        {
                            "title": full_title,
                            "author": authors,
                            "publisher": pub,
                            "publish_date": pub_date,
                            "list_price": lp,
                            "sale_price": sp,
                            "store": "Google Books",
                            "url": str(vi.get("infoLink") or vi.get("canonicalVolumeLink") or ""),
                            "image_url": img_url,
                            "isbn": gb_isbn,
                        },
                        default_store="Google Books",
                        physical_publishers=phys_pubs_local,
                    )
                    hits_out.append(item.to_dict())
            except Exception:
                pass
            return ("Google Books", hits_out)

        def _run_kingstone_detail_fallback() -> tuple:
            """金石堂精準 ISBN 搜尋直跳詳情頁（/basic/...）時，以 JSON-LD 或 og:title 補撈書目。"""
            hits_out: List[Dict[str, Any]] = []
            if not is_isbn_query:
                return ("金石堂(詳情頁)", hits_out)
            try:
                from bs4 import BeautifulSoup
                target_q = q_digits or norm_isbn or q
                url = f"https://www.kingstone.com.tw/search/key/{urllib.parse.quote(target_q)}"
                r = requests.get(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}, timeout=8, allow_redirects=True)
                if r.status_code != 200 or "displayunit" in r.text:
                    return ("金石堂(詳情頁)", hits_out)
                soup = BeautifulSoup(r.text, "html.parser")
                for sc_tag in soup.find_all("script", attrs={"type": "application/ld+json"}):
                    try:
                        raw_ld = json.loads(sc_tag.string or "")
                    except Exception:
                        continue
                    arr = raw_ld if isinstance(raw_ld, list) else [raw_ld]
                    for it in arr:
                        if not isinstance(it, dict) or str(it.get("@type") or "") not in ("Book", "Product"):
                            continue
                        d_title = str(it.get("name") or "").strip()
                        if not d_title:
                            continue
                        au_obj = it.get("author")
                        if isinstance(au_obj, list):
                            d_au = " / ".join(str(x.get("name") if isinstance(x, dict) else x).strip() for x in au_obj if x)
                        elif isinstance(au_obj, dict):
                            d_au = str(au_obj.get("name") or "").strip()
                        else:
                            d_au = str(au_obj or "").strip()
                        pub_obj = it.get("publisher")
                        d_pub = str(pub_obj.get("name") if isinstance(pub_obj, dict) else (pub_obj or "")).strip()
                        off = it.get("offers")
                        if isinstance(off, list):
                            off = off[0] if off else {}
                        sp = off.get("price") or off.get("lowPrice") if isinstance(off, dict) else None
                        d_img = it.get("image")
                        if isinstance(d_img, list):
                            d_img = d_img[0] if d_img else ""
                        item = BookItem.from_raw(
                            {
                                "title": d_title,
                                "author": d_au,
                                "publisher": d_pub,
                                "publish_date": str(it.get("datePublished") or ""),
                                "list_price": sp,
                                "sale_price": sp,
                                "isbn": normalize_isbn(str(it.get("isbn") or target_q)),
                                "store": "金石堂",
                                "url": str(it.get("url") or r.url),
                                "image_url": str(d_img or ""),
                            },
                            default_store="金石堂",
                            physical_publishers=phys_pubs_local,
                        )
                        hits_out.append(item.to_dict())
            except Exception:
                pass
            return ("金石堂(詳情頁)", hits_out)

        def _run_ncl_isbn() -> tuple:
            """國家圖書館台灣 ISBN 書目庫（isbn.ncl.edu.tw）：涵蓋全台出版漫畫／輕小說／冷門絕版書。"""
            hits_out: List[Dict[str, Any]] = []
            try:
                from bs4 import BeautifulSoup
                sess = requests.Session()
                hdr = {"User-Agent": "Mozilla/5.0 BookTracker/" + APP_VERSION}
                r1 = sess.get("https://isbn.ncl.edu.tw/NEW_ISBNNet/H30_SearchBooks.php?&Pfuncid=281&Pact=init4Simple", headers=hdr, timeout=9)
                if r1.status_code != 200:
                    return ("國圖ISBN庫", hits_out)
                sp1 = BeautifulSoup(r1.text, "html.parser")
                tok_el = sp1.find("input", {"name": "csrftoken"})
                tok = str(tok_el.get("value") or "") if tok_el else ""
                qs_str = urllib.parse.urlencode({
                    "FO_SearchField0": "ISBN" if is_isbn_query else "Title",
                    "FO_SearchValue0": (q_digits or norm_isbn or q) if is_isbn_query else q,
                    "FB_clicked": "FB_開始查詢",
                    "FB_pageSID": "Simple",
                    "csrftoken": tok,
                    "FO_Match": "2",
                    "FB_Search": " 開始查詢 ",
                    "FO_每頁筆數": "10",
                    "FO_目前頁數": "1",
                    "FB_ListOri": "",
                })
                b64 = base64.b64encode(qs_str.encode("utf-8")).decode("ascii")
                r2 = sess.post(
                    "https://isbn.ncl.edu.tw/NEW_ISBNNet/H30_SearchBooks.php?&Pact=DisplayAll4Simple",
                    data={"_b64": b64},
                    headers=hdr,
                    timeout=9,
                )
                if r2.status_code != 200:
                    return ("國圖ISBN庫", hits_out)
                sp2 = BeautifulSoup(r2.text, "html.parser")
                rb = sp2.find(id="ResultBox")
                if not rb:
                    return ("國圖ISBN庫", hits_out)
                for tr in rb.find_all("tr"):
                    tds = tr.find_all("td")
                    if len(tds) < 6:
                        continue
                    idx_t = tds[0].get_text(strip=True)
                    if not idx_t.isdigit():
                        continue
                    n_title = tds[2].get_text(" ", strip=True)
                    if not n_title:
                        continue
                    n_author = tds[3].get_text(" ", strip=True)
                    n_pub = tds[4].get_text(" ", strip=True)
                    n_date = tds[5].get_text(" ", strip=True)
                    m_roc = re.match(r"^(\d{2,3})/(\d{1,2})", n_date)
                    if m_roc:
                        n_date = f"{int(m_roc.group(1)) + 1911}-{int(m_roc.group(2)):02d}-01"
                    item = BookItem.from_raw(
                        {
                            "title": n_title,
                            "author": n_author,
                            "publisher": n_pub,
                            "publish_date": n_date,
                            "isbn": (q_digits or norm_isbn) if is_isbn_query else "",
                            "store": "國圖ISBN庫",
                            "url": "https://isbn.ncl.edu.tw/NEW_ISBNNet/",
                        },
                        default_store="國圖ISBN庫",
                        physical_publishers=phys_pubs_local,
                    )
                    hits_out.append(item.to_dict())
                    if len(hits_out) >= 4:
                        break
            except Exception:
                pass
            return ("國圖ISBN庫", hits_out)

        def _run_sanmin() -> tuple:
            """三民網路書店（sanmin.com.tw）ISBN／書名反查。"""
            hits_out: List[Dict[str, Any]] = []
            try:
                from bs4 import BeautifulSoup
                sm_url = (
                    f"https://www.sanmin.com.tw/search/index/?ct=ISBN&qu={urllib.parse.quote(q_digits or norm_isbn or q)}"
                    if is_isbn_query
                    else f"https://www.sanmin.com.tw/search/index/?ct=K&qu={urllib.parse.quote(q)}"
                )
                r = requests.get(sm_url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}, timeout=8)
                if r.status_code != 200:
                    return ("三民網路書店", hits_out)
                sp = BeautifulSoup(r.text, "html.parser")
                for info_div in sp.select("div.Info")[:4]:
                    t_a = info_div.select_one("div.Title a[href*='/product/index/']") or info_div.select_one("div.Title a")
                    if not t_a:
                        continue
                    h3 = t_a.find("h3")
                    s_title = (h3.get_text(" ", strip=True) if h3 else t_a.get_text(" ", strip=True)).strip()
                    s_title = re.sub(r"^\d+\.\s*", "", s_title).strip()
                    if not s_title:
                        continue
                    href = str(t_a.get("href") or "")
                    full_url = href if href.startswith("http") else f"https://www.sanmin.com.tw{href}"
                    pd_el = info_div.select_one("span.PublishDate")
                    pd_txt = pd_el.get_text(" ", strip=True) if pd_el else ""
                    m_pd = re.search(r"(\d{4}[/-]\d{1,2}[/-]\d{1,2})", pd_txt)
                    au_el = info_div.select_one("span.Author")
                    s_au = re.sub(r"^作者[：:]\s*", "", au_el.get_text(" ", strip=True)).strip() if au_el else ""
                    pub_el = info_div.select_one("span.Publisher")
                    s_pub = re.sub(r"^出版社[：:]\s*", "", pub_el.get_text(" ", strip=True)).strip() if pub_el else ""
                    parent_txt = info_div.parent.get_text(" ", strip=True) if info_div.parent else info_div.get_text(" ", strip=True)
                    m_sp = re.search(r"優惠價[^\d]{0,12}(\d{2,5})\s*元", parent_txt)
                    m_lp = re.search(r"定價[^\d]{0,12}(\d{2,5})\s*元", parent_txt)
                    lp = int(m_lp.group(1)) if m_lp else None
                    sp_val = int(m_sp.group(1)) if m_sp else lp
                    item = BookItem.from_raw(
                        {
                            "title": s_title,
                            "author": s_au,
                            "publisher": s_pub,
                            "publish_date": m_pd.group(1).replace("/", "-") if m_pd else "",
                            "list_price": lp,
                            "sale_price": sp_val,
                            "isbn": (q_digits or norm_isbn) if is_isbn_query else "",
                            "store": "三民網路書店",
                            "url": full_url,
                        },
                        default_store="三民網路書店",
                        physical_publishers=phys_pubs_local,
                    )
                    hits_out.append(item.to_dict())
            except Exception:
                pass
            return ("三民網路書店", hits_out)

        def _run_taaze() -> tuple:
            """讀冊生活 TAAZE（taaze.tw）ISBN／書名反查（涵蓋新書與絕版二手書目）。"""
            hits_out: List[Dict[str, Any]] = []
            try:
                import urllib3
                from bs4 import BeautifulSoup
                tz_url = "https://www.taaze.tw/rwd_searchResult.html?keyType%5B%5D=0&keyword%5B%5D=" + urllib.parse.quote(
                    (q_digits or norm_isbn or q) if is_isbn_query else q
                )
                hdr = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
                try:
                    r = requests.get(tz_url, headers=hdr, timeout=8)
                except requests.exceptions.SSLError:
                    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
                    r = requests.get(tz_url, headers=hdr, timeout=8, verify=False)
                if r.status_code != 200:
                    return ("讀冊生活", hits_out)
                sp = BeautifulSoup(r.text, "html.parser")
                # v5.0.4：優先解析讀冊新版 <div class="media" data-TITLE_MAIN=...> 結構
                for blk in sp.select("div.media[data-title_main], div.media[data-TITLE_MAIN]")[:4]:
                    t_title = str(blk.get("data-title_main") or blk.get("data-TITLE_MAIN") or "").strip()
                    if not t_title or "資料搜尋中" in t_title:
                        continue
                    a = blk.find("a", href=re.compile(r"/products/\d+"))
                    href = str(a.get("href") or "") if a else ""
                    full_url = href if href.startswith("http") else (f"https://www.taaze.tw{href}" if href else tz_url)
                    pub_s = str(blk.get("data-pubnm_main") or blk.get("data-PUBNM_MAIN") or "").strip()
                    lp_raw = str(blk.get("data-listprice_28") or "").strip()
                    sp_raw = str(blk.get("data-saleprice_28") or "").strip()
                    lp_val = int(lp_raw) if lp_raw.isdigit() else None
                    sp_val = int(sp_raw) if sp_raw.isdigit() else lp_val
                    au_el = blk.select_one(".author")
                    au_s = re.sub(r"^作者[：:]\s*", "", au_el.get_text(" ", strip=True)).strip() if au_el else ""
                    txt_m = blk.get_text(" ", strip=True)
                    m_pd = re.search(r"出版日期[：:]\s*(\d{4}[/-]\d{1,2}[/-]\d{1,2})", txt_m)
                    cov_el = blk.find(attrs={"data-bg_url": True})
                    cov_u = str(cov_el.get("data-bg_url") or "").strip() if cov_el else ""
                    if cov_u.startswith("//"):
                        cov_u = "https:" + cov_u
                    item = BookItem.from_raw(
                        {
                            "title": t_title,
                            "author": au_s,
                            "publisher": pub_s,
                            "publish_date": m_pd.group(1).replace("/", "-") if m_pd else "",
                            "list_price": lp_val,
                            "sale_price": sp_val,
                            "isbn": (q_digits or norm_isbn) if is_isbn_query else "",
                            "store": "讀冊生活",
                            "url": full_url,
                            "image_url": cov_u,
                        },
                        default_store="讀冊生活",
                        physical_publishers=phys_pubs_local,
                    )
                    hits_out.append(item.to_dict())
                if not hits_out:
                    for blk in sp.select(".bookCaption")[:4]:
                        a = blk.find("a", href=re.compile(r"/products/\d+"))
                        if not a:
                            continue
                        t_title = a.get_text(" ", strip=True)
                        if not t_title or "資料搜尋中" in t_title:
                            continue
                        href = str(a.get("href") or "")
                        full_url = href if href.startswith("http") else f"https://www.taaze.tw{href}"
                        txt = blk.get_text(" ", strip=True)
                        m_au = re.search(r"作者[：:]\s*([^\s出版]{1,40})", txt)
                        m_pd = re.search(r"出版日期[：:]\s*(\d{4}[/-]\d{1,2}[/-]\d{1,2})", txt)
                        m_pub = re.search(r"出版社[：:]\s*([^\s「」『』]{2,30})", txt)
                        m_pr = re.search(r"(?:特價|優惠價|定價)\s*[：:]?\s*(?:NT\$|\$)?\s*(\d{2,5})", txt)
                        p_val = int(m_pr.group(1)) if m_pr else None
                        item = BookItem.from_raw(
                            {
                                "title": t_title,
                                "author": m_au.group(1).strip() if m_au else "",
                                "publisher": m_pub.group(1).strip() if m_pub else "",
                                "publish_date": m_pd.group(1).replace("/", "-") if m_pd else "",
                                "list_price": p_val,
                                "sale_price": p_val,
                                "isbn": (q_digits or norm_isbn) if is_isbn_query else "",
                                "store": "讀冊生活",
                                "url": full_url,
                            },
                            default_store="讀冊生活",
                            physical_publishers=phys_pubs_local,
                        )
                        hits_out.append(item.to_dict())
            except Exception:
                pass
            return ("讀冊生活", hits_out)

        def _run_google_cse() -> tuple:
            """預留接口：Google Custom Search API（僅於設定檔同時填入 google_cse_api_key 與 google_cse_cx 時啟用）。"""
            hits_out: List[Dict[str, Any]] = []
            cse_key = str(cfg_obj.get("google_cse_api_key") or "").strip()
            cse_cx = str(cfg_obj.get("google_cse_cx") or "").strip()
            if not (cse_key and cse_cx and q):
                return ("Google 搜尋 (CSE)", hits_out)
            try:
                r = requests.get(
                    "https://www.googleapis.com/customsearch/v1",
                    params={"key": cse_key, "cx": cse_cx, "q": q, "num": 4},
                    timeout=7,
                )
                if r.status_code != 200:
                    return ("Google 搜尋 (CSE)", hits_out)
                for it in (r.json() or {}).get("items") or []:
                    raw_t = re.sub(
                        r"\s*[-－|｜]\s*(?:博客來|金石堂|誠品線上|讀墨|Readmoo|三民網路書店|讀冊生活|BOOK☆WALKER|東立|台灣角川).*$",
                        "",
                        str(it.get("title") or ""),
                        flags=re.IGNORECASE,
                    ).strip()
                    if not raw_t:
                        continue
                    pm = it.get("pagemap") or {}
                    meta = (pm.get("metatags") or [{}])[0] if isinstance(pm.get("metatags"), list) else {}
                    thumb = (pm.get("cse_thumbnail") or [{}])[0] if isinstance(pm.get("cse_thumbnail"), list) else {}
                    img = str(meta.get("og:image") or thumb.get("src") or "")
                    item = BookItem.from_raw(
                        {
                            "title": raw_t,
                            "author": str(meta.get("book:author") or meta.get("author") or ""),
                            "publisher": str(meta.get("book:publisher") or ""),
                            "publish_date": str(meta.get("book:release_date") or ""),
                            "isbn": normalize_isbn(str(meta.get("book:isbn") or ((q_digits or norm_isbn) if is_isbn_query else ""))),
                            "store": "Google 搜尋 (CSE)",
                            "url": str(it.get("link") or ""),
                            "image_url": img,
                        },
                        default_store="Google 搜尋 (CSE)",
                        physical_publishers=phys_pubs_local,
                    )
                    hits_out.append(item.to_dict())
            except Exception:
                pass
            return ("Google 搜尋 (CSE)", hits_out)

        def _run_tongli_code() -> tuple:
            """v5.0.4：支援直接以東立書號（例：NE0204001A）查詢東立官網詳情頁。"""
            hits_out: List[Dict[str, Any]] = []
            m_bd = re.match(r"^([A-Z]{2}\d{5,8}[A-Z]?)$", q, re.IGNORECASE)
            if not m_bd:
                return ("東立官網", hits_out)
            try:
                from bs4 import BeautifulSoup
                bd = m_bd.group(1).upper()
                tl_url = f"https://www.tongli.com.tw/BooksDetail.aspx?Bd={urllib.parse.quote(bd)}"
                r_tl = requests.get(tl_url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}, timeout=8)
                if r_tl.status_code == 200:
                    sp_tl = BeautifulSoup(r_tl.text, "html.parser")
                    og_t = sp_tl.find("meta", attrs={"property": "og:title"})
                    raw_og = str(og_t.get("content") or "").strip() if og_t else ""
                    if raw_og and not raw_og.startswith("東立"):
                        tl_title, tl_au = raw_og, ""
                        if " - " in raw_og:
                            parts = raw_og.rsplit(" - ", 1)
                            tl_title, tl_au = parts[0].strip(), parts[1].strip()
                        og_i = sp_tl.find("meta", attrs={"property": "og:image"})
                        img_u = str(og_i.get("content") or "").strip() if og_i else ""
                        dt_el = sp_tl.find(id="ContentPlaceHolder1_UplineDate")
                        isb_el = sp_tl.find(id="ContentPlaceHolder1_ISBN")
                        pr_el = sp_tl.find(id="ContentPlaceHolder1_Price")
                        pr_m = re.search(r"(\d{2,5})", pr_el.get_text(" ", strip=True)) if pr_el else None
                        lp_v = int(pr_m.group(1)) if pr_m else None
                        item = BookItem.from_raw(
                            {
                                "title": tl_title,
                                "author": tl_au,
                                "publisher": "東立",
                                "publish_date": (dt_el.get_text(strip=True).replace("/", "-") if dt_el else ""),
                                "list_price": lp_v,
                                "sale_price": lp_v,
                                "isbn": normalize_isbn(isb_el.get_text(strip=True) if isb_el else ""),
                                "store": "東立官網",
                                "url": tl_url,
                                "image_url": img_u,
                            },
                            default_store="東立官網",
                            physical_publishers=phys_pubs_local,
                        )
                        hits_out.append(item.to_dict())
            except Exception:
                pass
            return ("東立官網", hits_out)

        def _run_books_ext_relay() -> tuple:
            """v5.0.4（方案 B）：若瀏覽器伴侶套件在線，並行透過使用者 Chrome Session 代搜博客來（完全避開 403）。"""
            relay = get_books_ext_search_relay()
            if not relay.is_online():
                return ("博客來(套件代搜)", [])
            items_ext, _ = relay.enqueue_and_wait(q, q_digits or norm_isbn, timeout_sec=6.5)
            return ("博客來(套件代搜)", items_ext)

        tasks = []
        with ThreadPoolExecutor(max_workers=11) as pool:
            for sc in scrapers:
                if sc.enabled and sc.supports_search and sc.module and not sc.load_error:
                    sources_tried.append(sc.store_name)
                    tasks.append(pool.submit(_run_scraper, sc))
            if q:
                sources_tried.extend(["國圖ISBN庫", "三民網路書店", "讀冊生活", "Google Books"])
                tasks.append(pool.submit(_run_ncl_isbn))
                tasks.append(pool.submit(_run_sanmin))
                tasks.append(pool.submit(_run_taaze))
                tasks.append(pool.submit(_run_google_books))
                if re.match(r"^[A-Z]{2}\d{5,8}[A-Z]?$", q, re.IGNORECASE):
                    sources_tried.append("東立官網")
                    tasks.append(pool.submit(_run_tongli_code))
                if get_books_ext_search_relay().is_online():
                    sources_tried.append("博客來(套件代搜)")
                    tasks.append(pool.submit(_run_books_ext_relay))
                if is_isbn_query:
                    tasks.append(pool.submit(_run_kingstone_detail_fallback))
                target_jp_isbn = q_digits or norm_isbn
                if target_jp_isbn and (target_jp_isbn.startswith("9784") or target_jp_isbn.startswith("9794") or (len(target_jp_isbn) == 10 and target_jp_isbn.startswith("4"))):
                    sources_tried.append("openBD(日本)")
                    tasks.append(pool.submit(lambda: ("openBD(日本)", _search_openbd(target_jp_isbn, phys_pubs_local))))
                if compare_all:
                    sources_tried.append("博客來(快取)")
                    tasks.append(pool.submit(lambda: ("博客來(快取)", _search_local_books_cache(q, q_digits, phys_pubs_local))))
                    sources_tried.append("我的書單(同系列+1)")
                    tasks.append(pool.submit(lambda: ("我的書單(同系列+1)", _search_my_sheet_series(q, q_digits, phys_pubs_local))))
            for fut in as_completed(tasks):
                try:
                    sname, slist = fut.result()
                    if sname == "金石堂(詳情頁)":
                        if slist and not per_source_results.get("金石堂"):
                            per_source_results["金石堂"] = slist
                    else:
                        per_source_results[sname] = slist
                except Exception:
                    pass

        # 若已設定 Google Custom Search API 且各店皆查無結果（或比對模式少於 3 筆），自動啟動最後一層備援
        total_found_so_far = sum(len(v or []) for v in per_source_results.values())
        if cfg_obj.get("google_cse_api_key") and cfg_obj.get("google_cse_cx") and (total_found_so_far == 0 or (compare_all and total_found_so_far < 3)):
            sources_tried.append("Google 搜尋 (CSE)")
            cse_name, cse_list = _run_google_cse()
            per_source_results[cse_name] = cse_list

        # 保留各書店獨立候選（同店內才去重），並標註每筆資料完整度分數，供使用者跨書店比對資料量！
        per_store_candidates: List[Dict[str, Any]] = []
        per_source_counts: Dict[str, int] = {}
        store_order = list(priority) + ["博客來(套件代搜)", "東立官網", "三民網路書店", "讀冊生活", "國圖ISBN庫", "博客來(快取)", "openBD(日本)", "Google Books", "Google 搜尋 (CSE)", "我的書單(同系列+1)"]

        def _srank(sn: str) -> int:
            try:
                return store_order.index(sn)
            except ValueError:
                return len(store_order) + 1

        for sname in sorted(per_source_results.keys(), key=_srank):
            slist = per_source_results.get(sname) or []
            seen_in_store = set()
            kept: List[Dict[str, Any]] = []
            for c in slist:
                dk = (normalize_isbn(str(c.get("isbn") or "")), str(c.get("title") or "").strip().lower())
                if dk in seen_in_store:
                    continue
                seen_in_store.add(dk)
                _score_candidate_completeness(c)
                kept.append(c)
            per_source_counts[sname] = len(kept)
            per_store_candidates.extend(kept)

        def _cand_sort(c: Dict[str, Any]) -> tuple:
            exact_isbn = 0 if (norm_isbn and normalize_isbn(str(c.get("isbn") or "")) == norm_isbn) else 1
            comp_desc = -int(c.get("completeness_score") or 0)
            return (exact_isbn, comp_desc, _srank(str(c.get("store") or "")))

        per_store_candidates.sort(key=_cand_sort)

        # 為自動反查產生最佳合併預覽（best），同時在 candidates 保留「未合併的各店比對卡片」
        best_book = None
        if per_store_candidates:
            # 挑選非「我的書單」優先當 best，並補齊欄位
            primary = next((c for c in per_store_candidates if not c.get("is_series_template")), per_store_candidates[0])
            best_book = dict(primary)
            if norm_isbn and not best_book.get("isbn"):
                best_book["isbn"] = norm_isbn
            for other in per_store_candidates:
                if other.get("is_series_template"):
                    continue
                same_id = (
                    (best_book.get("isbn") and other.get("isbn") and best_book["isbn"] == other["isbn"])
                    or (best_book.get("book_key") and other.get("book_key") == best_book["book_key"])
                )
                if same_id:
                    for fld in ("image_url", "author", "publisher", "publish_date", "list_price", "sale_price", "url", "isbn"):
                        if not best_book.get(fld) and other.get(fld):
                            best_book[fld] = other[fld]
            _score_candidate_completeness(best_book)

        limit_n = 20 if compare_all else 12
        return {
            "best": best_book,
            "candidates": per_store_candidates[:limit_n],
            "sources_tried": sources_tried,
            "per_source_counts": per_source_counts,
        }

    def _resolve_scan_mode(
        bs_cfg: Dict[str, Any],
        scan_mode_override: Any = None,
        auto_transfer_override: Any = None,
    ) -> str:
        if isinstance(scan_mode_override, str) and scan_mode_override in ("confirm", "auto", "test"):
            return scan_mode_override
        if auto_transfer_override is not None:
            return "auto" if bool(auto_transfer_override) else "confirm"
        cfg_mode = str(bs_cfg.get("scan_mode") or "").strip().lower()
        if cfg_mode in ("confirm", "auto", "test"):
            return cfg_mode
        return "confirm"

    def handle_scanned_barcode(
        barcode_raw: str,
        source: str = "manual",
        auto_transfer_override: Any = None,
        scan_mode_override: Any = None,
    ) -> Dict[str, Any]:
        """統一處理來自 Cino COM3 硬體掃描槍、HID 鍵盤或鏡頭輸入的 10/13 碼條碼（支援 confirm/auto/test 三模式）。"""
        cfg = load_config()
        bs_cfg = cfg.get("barcode_scanner") or {}
        phys_pubs = cfg.get("physical_publishers") or ["東立"]
        play_snd = bool(bs_cfg.get("play_sound", True))
        scan_mode = _resolve_scan_mode(bs_cfg, scan_mode_override, auto_transfer_override)
        is_test = (scan_mode == "test")
        auto_transfer = (scan_mode == "auto")

        isbn = extract_barcode_digits(barcode_raw)
        ts = datetime.now().strftime("%H:%M:%S")
        scan_id = str(uuid.uuid4())[:8]
        if not isbn:
            if play_snd:
                play_scan_sound("error")
            return {
                "ok": False, "scan_id": scan_id, "ts": ts, "barcode": str(barcode_raw),
                "source": source, "scan_mode": scan_mode, "test_mode": is_test,
                "status": "invalid", "message": "非有效的 10 或 13 碼 ISBN/EAN 條碼",
            }

        # 收到條碼當下立刻給出清脆收訊短音＋「處理中」即時卡片，讓使用者馬上知道已感應到條碼！
        if play_snd:
            play_scan_sound("ack")
        barcode_scanner.record_scan_result({
            "ok": True,
            "scan_id": scan_id,
            "ts": ts,
            "barcode": isbn,
            "source": source,
            "scan_mode": scan_mode,
            "test_mode": is_test,
            "status": "processing",
            "title": "",
            "message": "⏳ 已收到條碼！正在極速比對表單與線上書目...",
        })

        gas = get_gas()
        # v3.0.2：按需檢查雲端版本戳（30 秒冷卻：連刷多本書不重複查，手機剛入庫則立即自動同步最新表單！）
        state, _rev_changed, _cloud_rev = ensure_sheet_state_fresh(max_check_age_sec=30.0, force_check=False)

        test_prefix = "🧪 [測試純查詢] " if is_test else ""

        # 1. 先檢查「已購買清單(新)」
        for r in state.get("purchased") or []:
            if normalize_isbn(str(r.get("ISBN") or "")) == isbn:
                if play_snd:
                    play_scan_sound("warn")
                title = str(r.get("書名") or "")
                pdate = str(r.get("購買日期") or "")
                logger.warn("BARCODE", "barcode.already_purchased", f"{test_prefix}條碼 {isbn} 已在「已購買清單(新)」：{title}（購買日 {pdate}）")
                if source != "manual_ui" and not is_test:
                    dispatch_notification(cfg, "⚠️ 這本書已經買過囉！", f"《{title}》\n購買日期：{pdate}", color=0xEF4444)
                return {
                    "ok": True,
                    "scan_id": scan_id,
                    "ts": ts,
                    "barcode": isbn,
                    "source": source,
                    "scan_mode": scan_mode,
                    "test_mode": is_test,
                    "status": "already_purchased",
                    "title": title,
                    "publisher": str(r.get("出版社") or ""),
                    "purchased_date": pdate,
                    "message": f"{test_prefix}已在「已購買清單(新)」（購買日：{pdate}）",
                }

        # 2. 檢查「待購買清單」與「電子書待購買清單」
        def _find_wishlist_by_isbn(target_isbn: str):
            for s_key, s_label, rows in (
                ("physical", "待購買清單", state.get("wishlist") or []),
                ("ebook", "電子書待購買清單", state.get("ebook_wishlist") or []),
            ):
                for r in rows:
                    if normalize_isbn(str(r.get("ISBN") or "")) == target_isbn:
                        return s_key, s_label, r
            return None, None, None

        wl_src, wl_label, wl_row = _find_wishlist_by_isbn(isbn)

        # 3. 若試算表尚未命中 ISBN，更新進度並線上反查誠品／金石堂／Google Books（取得書名與完整資訊，同時反比無 ISBN 的待購／已購書！）
        online_book: Dict[str, Any] = {}
        online_candidates: List[Dict[str, Any]] = []
        if not wl_row:
            barcode_scanner.record_scan_result({
                "ok": True,
                "scan_id": scan_id,
                "ts": ts,
                "barcode": isbn,
                "source": source,
                "scan_mode": scan_mode,
                "test_mode": is_test,
                "status": "processing",
                "title": "",
                "message": "🔍 表單內無此 ISBN，正在跨 7 大書庫反查（誠品／金石堂／國圖／三民／讀冊／Google Books）...",
            })
            lookup_res = lookup_barcode_online(isbn, isbn, cfg)
            online_book = lookup_res.get("best") or {}
            online_candidates = lookup_res.get("candidates") or []

            # 若線上查到了書名，回頭比對「已購買清單(新)」與待購清單中尚無 ISBN 的書！
            if online_book and online_book.get("book_key"):
                ob_key = online_book["book_key"]
                for r in (state.get("purchased") or []):
                    rk = str(r.get("辨識鍵") or "").strip()
                    if not rk and r.get("書名"):
                        rk = BookItem.from_raw({"title": r.get("書名")}, physical_publishers=phys_pubs).book_key
                    if rk == ob_key:
                        if play_snd:
                            play_scan_sound("warn")
                        title_p = str(r.get("書名") or online_book.get("title") or "")
                        logger.warn("BARCODE", "barcode.already_purchased", f"{test_prefix}重複提醒（線上反查書名命中）：《{title_p}》（ISBN {isbn}）已在已購買清單")
                        return {
                            "ok": True,
                            "scan_id": scan_id,
                            "ts": ts,
                            "barcode": isbn,
                            "source": source,
                            "scan_mode": scan_mode,
                            "test_mode": is_test,
                            "status": "already_purchased",
                            "title": title_p,
                            "publisher": str(r.get("出版社") or online_book.get("publisher") or ""),
                            "purchased_date": str(r.get("購買日期") or ""),
                            "book": online_book,
                            "message": f"{test_prefix}⚠️ 您已經買過這本書囉！（已購日期：{r.get('購買日期') or '歷史紀錄'}）",
                        }

                for s_key, s_label, rows in (
                    ("physical", "待購買清單", state.get("wishlist") or []),
                    ("ebook", "電子書待購買清單", state.get("ebook_wishlist") or []),
                ):
                    for r in rows:
                        rk = str(r.get("辨識鍵") or "").strip()
                        if not rk and r.get("書名"):
                            rk = BookItem.from_raw({"title": r.get("書名")}, physical_publishers=phys_pubs).book_key
                        if rk == ob_key:
                            wl_src, wl_label, wl_row = s_key, s_label, r
                            break
                    if wl_row:
                        break

        if wl_row:
            title = str(wl_row.get("書名") or "")
            bk = str(wl_row.get("辨識鍵") or title).strip()
            if is_test:
                if play_snd:
                    play_scan_sound("success")
                logger.info("BARCODE", "barcode.test_wishlist", f"🧪 [測試純查詢] 條碼 {isbn} 命中「{wl_label}」：《{title}》（未異動試算表）")
                return {
                    "ok": True,
                    "scan_id": scan_id,
                    "ts": ts,
                    "barcode": isbn,
                    "source": source,
                    "scan_mode": "test",
                    "test_mode": True,
                    "status": "matched_wishlist",
                    "title": title,
                    "publisher": str(wl_row.get("出版社") or ""),
                    "from_sheet": wl_label,
                    "source_sheet": wl_src,
                    "book_key": bk,
                    "message": f"🧪 [測試純查詢] 命中「{wl_label}」（100% 唯讀，絕不寫入試算表）",
                }
            if auto_transfer and gas.is_configured():
                if _can_use_local_first(state):
                    list_field = "wishlist" if wl_src == "physical" else "ebook_wishlist"
                    state[list_field] = [x for x in (state.get(list_field) or []) if str(x.get("辨識鍵") or x.get("書名") or "").strip() != bk]
                    moved = dict(wl_row)
                    moved["購買日期"] = datetime.now().strftime("%Y-%m-%d")
                    if not moved.get("ISBN"):
                        moved["ISBN"] = isbn
                    if not moved.get("載體類型"):
                        moved["載體類型"] = "電子書" if wl_src == "ebook" else "實體書"
                    _local_merge_purchased_rows(state, [{
                        "title": moved.get("書名", title),
                        "volume_label": moved.get("集數", ""),
                        "edition": moved.get("版本", "普通版"),
                        "author": moved.get("作者", ""),
                        "publisher": moved.get("出版社", ""),
                        "publish_date": moved.get("出版日", ""),
                        "list_price": moved.get("定價", ""),
                        "sale_price": moved.get("優惠價", ""),
                        "store": moved.get("書店來源", ""),
                        "url": moved.get("連結", ""),
                        "added_date": moved.get("加入日期", ""),
                        "note": moved.get("備註", ""),
                        "media_type": moved.get("載體類型", ""),
                        "circle": moved.get("社團", ""),
                        "isbn": moved.get("ISBN", isbn),
                        "book_key": bk,
                        "record_id": str(moved.get("系統ID") or ""),
                        "purchased_date": moved["購買日期"],
                    }], moved["購買日期"])
                    _save_sheet_state_with_meta(state)
                    op = sync_engine.enqueue({
                        "op": "transfer",
                        "sheet_type": wl_src,
                        "source_sheet": wl_src,
                        "book_key": bk,
                        "book_keys": [bk],
                        "orig_title": title,
                        "record_id": str(wl_row.get("系統ID") or ""),
                    })
                    if play_snd:
                        play_scan_sound("success")
                    logger.success("BARCODE", "barcode.transferred.local", f"⚡ 刷碼本機秒轉已購：《{title}》（ISBN {isbn}｜原分頁：{wl_label}｜排隊批次同步）")
                    if source != "manual_ui":
                        dispatch_notification(cfg, "✅ 刷碼已自動轉入已購買！", f"《{title}》\nISBN：{isbn}", color=0x10B981)
                    return {
                        "ok": True,
                        "local_first": True,
                        "op_id": op["op_id"],
                        "sync_status": sync_engine.get_status(),
                        "scan_id": scan_id,
                        "ts": ts,
                        "barcode": isbn,
                        "source": source,
                        "scan_mode": "auto",
                        "test_mode": False,
                        "status": "transferred",
                        "title": title,
                        "publisher": str(wl_row.get("出版社") or ""),
                        "from_sheet": wl_label,
                        "source_sheet": wl_src,
                        "book_key": bk,
                        "transferred": 1,
                        "reverted": False,
                        "message": f"⚡ 已秒速從「{wl_label}」轉移至「已購買清單(新)」並排隊同步雲端（若為誤刷可按右側「↩️ 誤刷復原」一鍵退回）",
                    }
                barcode_scanner.record_scan_result({
                    "ok": True,
                    "scan_id": scan_id,
                    "ts": ts,
                    "barcode": isbn,
                    "source": source,
                    "scan_mode": "auto",
                    "test_mode": False,
                    "status": "processing",
                    "title": title,
                    "message": f"⚡ 已命中「{wl_label}」，正在寫入 Google 試算表轉移至已購買...",
                })
                try:
                    t_res = gas.transfer_purchased([bk], source_sheet=wl_src)
                    # 立即更新本機快取（免再等一次 gas.get_state()），並於背景非同步校對雲端狀態
                    list_field = "wishlist" if wl_src == "physical" else "ebook_wishlist"
                    state[list_field] = [x for x in (state.get(list_field) or []) if str(x.get("辨識鍵") or x.get("書名") or "").strip() != bk]
                    moved = dict(wl_row)
                    moved["購買日期"] = datetime.now().strftime("%Y-%m-%d")
                    if not moved.get("ISBN"):
                        moved["ISBN"] = isbn
                    state.setdefault("purchased", []).append(moved)
                    storage.set_kv("sheet_state", state)
                    _schedule_bg_sheet_refresh()

                    if play_snd:
                        play_scan_sound("success")
                    logger.success("BARCODE", "barcode.transferred", f"刷碼自動轉入已購：《{title}》（ISBN {isbn}｜原分頁：{wl_label}）")
                    if source != "manual_ui":
                        dispatch_notification(cfg, "✅ 刷碼已自動轉入已購買！", f"《{title}》\nISBN：{isbn}", color=0x10B981)
                    return {
                        "ok": True,
                        "scan_id": scan_id,
                        "ts": ts,
                        "barcode": isbn,
                        "source": source,
                        "scan_mode": "auto",
                        "test_mode": False,
                        "status": "transferred",
                        "title": title,
                        "publisher": str(wl_row.get("出版社") or ""),
                        "from_sheet": wl_label,
                        "source_sheet": wl_src,
                        "book_key": bk,
                        "transferred": t_res.get("transferred", 1),
                        "reverted": False,
                        "message": f"已自動從「{wl_label}」轉移至「已購買清單(新)」（若為誤刷可按右側「↩️ 誤刷復原」一鍵退回）",
                    }
                except GasClientError as exc:
                    if play_snd:
                        play_scan_sound("error")
                    logger.error("BARCODE", "barcode.transfer_fail", f"刷碼轉移《{title}》失敗：{exc}")
                    return {"ok": False, "scan_id": scan_id, "ts": ts, "barcode": isbn, "source": source, "scan_mode": scan_mode, "test_mode": False, "status": "error", "title": title, "message": f"轉移失敗：{exc}"}

            if play_snd:
                play_scan_sound("success")
            logger.info("BARCODE", "barcode.matched_wishlist", f"條碼 {isbn} 命中「{wl_label}」：《{title}》（手動確認模式，待確認轉入）")
            return {
                "ok": True,
                "scan_id": scan_id,
                "ts": ts,
                "barcode": isbn,
                "source": source,
                "scan_mode": "confirm",
                "test_mode": False,
                "status": "matched_wishlist",
                "title": title,
                "publisher": str(wl_row.get("出版社") or ""),
                "from_sheet": wl_label,
                "source_sheet": wl_src,
                "book_key": bk,
                "message": f"🟡 命中「{wl_label}」（手動確認模式，請按右側「✅ 轉入已購買清單(新)」才寫入）",
            }

        if online_book:
            if play_snd:
                play_scan_sound("vip")
            logger.info(
                "BARCODE",
                "barcode.found_online",
                f"{test_prefix}條碼 {isbn} 不在清單內，已線上查得：《{online_book.get('title')}》（共 {len(online_candidates)} 筆候選）",
            )
            if source != "manual_ui" and not is_test:
                dispatch_notification(
                    cfg,
                    "🆕 刷到清單外新書（已自動查得書目）",
                    f"《{online_book.get('title')}》\n請至網頁點「🔍 核對並錄入」確認資料後入庫。",
                    color=0x3B82F6,
                )
            return {
                "ok": True,
                "scan_id": scan_id,
                "ts": ts,
                "barcode": isbn,
                "source": source,
                "scan_mode": scan_mode,
                "test_mode": is_test,
                "status": "found_online",
                "title": online_book.get("title", ""),
                "publisher": online_book.get("publisher", ""),
                "book": online_book,
                "candidates": online_candidates,
                "message": f"{test_prefix}不在表單內，已線上查得書目（{len(online_candidates)} 筆候選）" + ("（唯讀預覽）" if is_test else "，請點擊「🔍 核對並錄入」確認資料"),
            }

        if play_snd:
            play_scan_sound("error")
        logger.warn("BARCODE", "barcode.not_found", f"{test_prefix}條碼 {isbn} 不在表單內，且線上書店暫無此條碼資料")
        return {
            "ok": True,
            "scan_id": scan_id,
            "ts": ts,
            "barcode": isbn,
            "source": source,
            "scan_mode": scan_mode,
            "test_mode": is_test,
            "status": "not_found",
            "title": "",
            "candidates": [],
            "message": f"{test_prefix}不在表單內且線上暫查無此條碼" + ("（唯讀查詢）" if is_test else "，請點擊「🔍 核對並錄入」改用書名重搜或手動補填"),
        }

    scheduler = AutoRefreshManager(storage=storage, fetch_fn=run_fetch_books, logger=logger)
    barcode_scanner = HardwareBarcodeScanner(on_scan=handle_scanned_barcode, logger=logger)

    # ==================== 網頁首頁 ====================
    @app.route("/")
    def index_page():
        return send_from_directory(str(web_dir), "index.html")

    # ==================== 外附模組管理 ====================
    @app.route("/api/scrapers", methods=["GET"])
    def api_scrapers():
        cfg = load_config()
        scrapers = load_external_scrapers(cfg.get("enabled_scrapers"))
        return jsonify({
            "ok": True,
            "scrapers_dir": str(get_app_root() / "scrapers"),
            "scrapers": [s.to_meta() for s in scrapers],
        })

    # ==================== 新書抓取與勾選 ====================
    @app.route("/api/books", methods=["GET"])
    def api_get_books():
        cfg = load_config()
        phys_pubs, ebook_pubs, def_target = _routing_cfg(cfg)
        latest = storage.get_kv("latest_fetch") or {
            "fetched_at": "",
            "books": [],
            "reports": [],
            "raw_count": 0,
            "deduped_count": 0,
        }
        dismissed = storage.get_dismissed_keys()
        state_cache = storage.get_kv("sheet_state", {}) or {}
        legacy_cache = storage.get_kv("legacy_data")
        if state_cache or legacy_cache:
            live_index = _build_index_for_cfg(cfg, state_cache, legacy_cache)
            reannotate_book_dicts(latest.get("books", []), live_index)
        series_pub_map = build_series_publisher_map(state_cache, legacy_cache)
        series_history_targets = _get_series_history_targets_cached(state_cache)
        vip_cfg = cfg.get("vip_watch") or {}
        bl_cfg = cfg.get("blacklist") or {}
        creator_circle_idx_live = build_creator_circle_index(cfg.get("doujin_circles") or [])
        cover_idx_live = build_local_cover_index()
        for b in latest.get("books", []):
            pub = normalize_publisher(b.get("publisher", ""))
            if not pub:
                sk = b.get("series_key") or parse_book_title(b.get("title", "")).series_key
                pub = series_pub_map.get(sk, "")
            b["publisher"] = pub
            tgt, tgt_src = _resolve_book_target(
                cfg,
                pub,
                title=b.get("title", ""),
                series_name=b.get("series_name", ""),
                series_key=b.get("series_key", ""),
                history_targets=series_history_targets,
            )
            b["target_sheet"] = tgt
            b["target_source"] = tgt_src
            b["is_final_volume"] = is_final_volume_title(b.get("title", ""))
            b["dismissed"] = b.get("book_key") in dismissed
            linked_c = find_linked_circles_for_book(b, creator_circle_idx_live)
            b["linked_circles"] = [c["circle_name"] for c in linked_c]
            b["is_linked_illustrator"] = bool(linked_c)
            is_vip, vip_reasons = match_vip_watch(b, vip_cfg)
            is_bl, bl_reasons = match_blacklist(
                b,
                bl_cfg,
                exempt_genre=bool(is_vip or b.get("is_tracked") or linked_c),
            )
            b["is_vip"] = is_vip
            b["vip_reasons"] = vip_reasons
            b["is_blacklisted"] = is_bl
            b["blacklist_reasons"] = bl_reasons
            loc_cov = get_local_cover_url_from_index(
                cover_idx_live,
                isbn=str(b.get("isbn") or ""),
                book_key=str(b.get("book_key") or ""),
                title=str(b.get("title") or ""),
            )
            if loc_cov:
                b["local_cover_url"] = loc_cov
        return jsonify({"ok": True, **latest})

    @app.route("/api/fetch", methods=["POST"])
    def api_fetch():
        result = scheduler.run_fetch_exclusive("manual")
        if result.get("busy"):
            return jsonify({"ok": False, "busy": True, "error": "目前已有抓書任務正在背景執行中，請稍候完成"}), 409
        dismissed = storage.get_dismissed_keys()
        for b in result.get("books", []):
            b["dismissed"] = b.get("book_key") in dismissed
        return jsonify({"ok": True, **result})

    @app.route("/api/import_html", methods=["POST"])
    def api_import_html():
        """匯入本機另存的博客來 HTML 網頁或 CSV 書單（books_export.csv / comic_books_export.csv）並與現有新書合併去重。"""
        store_id = request.form.get("store_id") or "books"
        category = request.form.get("category") or "輕小說"
        uploaded = request.files.get("file")
        if not uploaded:
            return jsonify({"ok": False, "error": "請選擇要匯入的 .html 或 .csv 檔案"}), 400

        filename = (uploaded.filename or "").lower()
        raw_text = uploaded.read().decode("utf-8", errors="ignore")
        cfg = load_config()
        scrapers = load_external_scrapers(cfg.get("enabled_scrapers"))
        target = next((s for s in scrapers if s.store_id == store_id and s.supports_html_import and s.module), None)
        if not target:
            return jsonify({"ok": False, "error": f"找不到支援匯入的模組：{store_id}"}), 400

        if filename.endswith(".csv") and callable(getattr(target.module, "parse_local_csv", None)):
            parsed_raw = target.module.parse_local_csv(raw_text, category_label=category)
        else:
            parsed_raw = target.module.parse_local_html(raw_text, category_label=category)
        phys_pubs = cfg.get("physical_publishers") or ["東立"]
        new_items = [
            BookItem.from_raw(b, default_store=target.store_name, physical_publishers=phys_pubs)
            for b in parsed_raw if not b.get("is_ebook")
        ]

        latest = storage.get_kv("latest_fetch") or {"fetched_at": "", "books": [], "reports": [], "raw_count": 0}
        existing_items = [BookItem.from_raw(b, physical_publishers=phys_pubs) for b in latest.get("books", [])]
        merged = deduplicate_books(
            existing_items + new_items,
            store_priority=cfg.get("store_priority"),
            physical_publishers=phys_pubs,
            dedup_priority=cfg.get("dedup_priority"),
        )

        state = storage.get_kv("sheet_state", {}) or {}
        index = _build_index_for_cfg(cfg, state, storage.get_kv("legacy_data"))
        annotated = annotate_new_books(merged, index)

        latest["books"] = [b.to_dict() for b in annotated]
        latest["deduped_count"] = len(annotated)
        latest["fetched_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        storage.set_kv("latest_fetch", latest)
        logger.success("FETCH", "import_html.done", f"匯入本機檔案成功：{uploaded.filename}（新增 {len(new_items)} 筆，去重總計 {len(annotated)} 筆）")

        return jsonify({
            "ok": True,
            "imported_count": len(new_items),
            "total_count": len(annotated),
        })

    @app.route("/api/discord/test", methods=["POST"])
    def api_discord_test():
        """測試 Discord 官方唯讀 Bot Token 與頻道讀取權限。"""
        data = request.get_json(silent=True) or {}
        cfg = load_config()
        token = data.get("discord_bot_token") if "discord_bot_token" in data else cfg.get("discord_bot_token", "")
        cids = data.get("discord_channel_ids") if "discord_channel_ids" in data else cfg.get("discord_channel_ids", [])
        scrapers = load_external_scrapers(cfg.get("enabled_scrapers"))
        dsc = next((s for s in scrapers if s.store_id == "discord_books" and s.module), None)
        if not dsc or not callable(getattr(dsc.module, "test_connection", None)):
            logger.error("FETCH", "discord.test.missing", "找不到外部模組 scrapers/discord_books.py")
            return jsonify({"ok": False, "error": "找不到外部模組 scrapers/discord_books.py"}), 404
        logger.info("FETCH", "discord.test.start", f"開始測試 Discord Bot 連線與 {len(cids) if isinstance(cids, list) else 1} 個頻道權限")
        res = dsc.module.test_connection(token, cids)
        if res.get("ok"):
            logger.success("FETCH", "discord.test.ok", f"Discord Bot 連線測試成功（Bot：{res.get('bot_user', '')}）", json.dumps(res.get("channels", []), ensure_ascii=False))
        else:
            logger.error("FETCH", "discord.test.fail", f"Discord Bot 連線測試失敗：{res.get('error', '')}")
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.route("/api/discord/sync", methods=["POST"])
    def api_discord_sync():
        """單獨同步 Discord 速報頻道的博客來新書，補齊 ISBN 後與目前新書列表合併去重。"""
        t0 = time.monotonic()
        cfg = load_config()
        phys_pubs = cfg.get("physical_publishers") or ["東立"]
        scrapers = load_external_scrapers(cfg.get("enabled_scrapers"))
        dsc = next((s for s in scrapers if s.store_id == "discord_books" and s.module and not s.load_error), None)
        if not dsc:
            logger.error("FETCH", "discord.sync.missing", "找不到可用的 scrapers/discord_books.py 模組")
            return jsonify({"ok": False, "error": "找不到可用的 scrapers/discord_books.py 模組"}), 404
        logger.info("FETCH", "discord.sync.start", "開始單獨同步 Discord 博客來速報頻道")
        res = dsc.module.fetch_new_books(
            categories=cfg.get("categories") or ["輕小說", "漫畫"],
            limit_per_category=int(cfg.get("limit_per_category") or 60),
            config=cfg,
        )
        books_raw = res.get("books") or [] if isinstance(res, dict) else (res or [])
        warn = res.get("warning") or "" if isinstance(res, dict) else ""
        if not books_raw and warn:
            logger.warn("FETCH", "discord.sync.empty", f"Discord 同步無資料：{warn}")
            return jsonify({"ok": False, "error": warn}), 400

        new_items = [BookItem.from_raw(b, default_store="博客來", physical_publishers=phys_pubs) for b in books_raw]
        for item in new_items:
            if not item.isbn:
                try:
                    enrich_single_book(
                        item,
                        scrapers,
                        storage,
                        use_cache=True,
                        physical_publishers=phys_pubs,
                        require_isbn=True,
                        weights=cfg.get("enrich_weights"),
                        config=cfg,
                        preserve_primary_store=True,
                    )
                except Exception:
                    pass

        latest = storage.get_kv("latest_fetch") or {"fetched_at": "", "books": [], "reports": [], "raw_count": 0}
        existing_items = [BookItem.from_raw(b, physical_publishers=phys_pubs) for b in latest.get("books", [])]
        merged = deduplicate_books(
            existing_items + new_items,
            store_priority=cfg.get("store_priority"),
            physical_publishers=phys_pubs,
            dedup_priority=cfg.get("dedup_priority"),
        )
        try:
            resolve_missing_covers(merged, scrapers, config=cfg)
        except Exception:
            pass

        state = refresh_sheet_state_safe()
        legacy_cache = storage.get_kv("legacy_data")
        series_pub_map = build_series_publisher_map(state, legacy_cache, extra_books=merged)
        apply_series_publisher_inference(merged, series_pub_map, physical_publishers=phys_pubs)
        index = _build_index_for_cfg(cfg, state, legacy_cache)
        annotated = annotate_new_books(merged, index)

        latest["books"] = [b.to_dict() for b in annotated]
        latest["deduped_count"] = len(annotated)
        latest["fetched_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        storage.set_kv("latest_fetch", latest)
        logger.success(
            "FETCH",
            "discord.sync.done",
            f"Discord 博客來同步完成：讀取 {len(new_items)} 筆，合併去重後共 {len(annotated)} 筆（{time.monotonic() - t0:.1f}s）",
            warn,
        )

        return jsonify({
            "ok": True,
            "synced_count": len(new_items),
            "total_count": len(annotated),
            "warning": warn,
        })

    @app.route("/api/books/preflight", methods=["POST"])
    def api_preflight_books():
        """
        寫入前即時連線 Google 試算表抓取最新狀態，
        優先以 ISBN-13、其次以正規化書名與集數比對已購買與待購買分頁，回傳重複衝突清單與安全書單。
        """
        data = request.get_json(force=True) or {}
        selected = data.get("books") or []
        if not selected:
            return jsonify({"ok": False, "error": "尚未勾選任何書籍"}), 400
        try:
            gas = get_gas()
            if not gas.is_configured():
                return jsonify({"ok": False, "error": "尚未設定 Google Apps Script 網址"}), 400
            state = gas.get_state()
            storage.set_kv("sheet_state", state)
            cfg_cur = load_config()
            # v4.13.0 / v4.14.0：若試算表已有「同人社團」獨立分頁資料，雙向合併至本機 config（修正變數名稱對齊 state）
            cloud_circles = state.get("doujin_circles") if isinstance(state, dict) else None
            if isinstance(cloud_circles, list) and cloud_circles:
                try:
                    merged_dc, c_add, c_upd = merge_doujin_circle_records(
                        cfg_cur.get("doujin_circles") or [],
                        cloud_circles,
                        prefer_incoming_flags=True,
                    )
                    if c_add or c_upd:
                        cfg_cur = save_config({"doujin_circles": merged_dc})
                except Exception:
                    pass
            # v5.0.1（方案 B）：同步試算表後自動將新出現的作者／繪師／社團作者增量整合至創作人樞紐（嚴格跳過排除名單）
            try:
                from core.db.repositories.collection_repo import CollectionRepository as _CRepo
                sync_res_p = _CRepo().auto_sync_persons_from_library(state, cfg_cur.get("doujin_circles") or [])
                synced_v_now = int(storage.get_kv("collection_cloud_synced_schema_v") or 0)
                if synced_v_now < CURRENT_SCHEMA_VERSION or (sync_res_p.get("created") or sync_res_p.get("updated")):
                    _schedule_collection_cloud_sync("sheet_state_sync", delay_sec=5.0)
            except Exception:
                pass
            # 若設定了額外分頁歸類，同步背景抓取動態額外分頁內容
            extra_roles = cfg_cur.get("extra_sheet_roles") or {}
            need_extra = [k for k, v in extra_roles.items() if v in ("tracking_only", "wishlist", "purchased")]
            legacy_now = storage.get_kv("legacy_data") or {}
            if need_extra:
                try:
                    ex_res = gas.read_extra_sheets(need_extra)
                    if isinstance(ex_res, dict) and isinstance(ex_res.get("extra_sheets"), dict):
                        legacy_now["extra_sheets"] = ex_res["extra_sheets"]
                        storage.set_kv("legacy_data", legacy_now)
                except Exception:
                    pass
            index = _build_index_for_cfg(cfg_cur, state, legacy_now)
            checked = check_submit_conflicts(selected, index)
            # v4.15.2：同步檢核雙版本合併防重墓碑（source_links），若安全書單中命中已合併來源立即標記衝突
            try:
                from core.db.repositories.source_links_repo import SourceLinksRepository
                tomb_repo = SourceLinksRepository()
                still_safe = []
                for sb in checked.get("safe_books") or []:
                    hit_lk = tomb_repo.find_match_for_book(sb)
                    if hit_lk and hit_lk.get("is_tombstone"):
                        checked["conflicts"].append({
                            "title": sb.get("title") or "",
                            "isbn": sb.get("isbn") or "",
                            "status": "purchased",
                            "match_type": "tombstone",
                            "reason": f"🪦 已於雙版本合併吸收至主書（系統ID：{hit_lk.get('record_id')}），自動防重複收錄",
                            "book": sb,
                        })
                    else:
                        still_safe.append(sb)
                checked["safe_books"] = still_safe
            except Exception:
                pass
            if checked["conflicts"]:
                c_titles = "、".join(c.get("title", "")[:24] for c in checked["conflicts"][:5])
                logger.warn(
                    "BOOKS",
                    "books.preflight.conflicts",
                    f"寫入前即時防重複核對：送檢 {len(selected)} 本，發現 {len(checked['conflicts'])} 本重複衝突",
                    c_titles,
                )
            else:
                logger.info("BOOKS", "books.preflight.clean", f"寫入前即時防重複核對通過：送檢 {len(selected)} 本皆無重複")
            return jsonify({
                "ok": True,
                "conflicts": checked["conflicts"],
                "safe_books": checked["safe_books"],
                "checked_at": datetime.now().strftime("%H:%M:%S"),
            })
        except GasClientError as exc:
            logger.error("BOOKS", "books.preflight.error", f"寫入前即時核對試算表失敗：{exc}")
            return jsonify({"ok": False, "error": f"即時核對試算表失敗：{exc}"}), 400

    @app.route("/api/books/submit", methods=["POST"])
    def api_submit_books():
        """將勾選的新書依實體／電子書分流（或指定目標）批次寫入 Google 試算表並依集數排序。"""
        data = request.get_json(force=True) or {}
        selected = data.get("books") or []
        target_sheet = str(data.get("target_sheet") or "auto")
        force_allow_duplicates = bool(data.get("force_allow_duplicates", False))
        if not selected:
            return jsonify({"ok": False, "error": "尚未勾選任何書籍"}), 400
        logger.info(
            "BOOKS",
            "books.submit.start",
            f"準備寫入 {len(selected)} 本書籍至試算表（分流：{target_sheet}｜強制含重複：{force_allow_duplicates}）",
        )
        try:
            cfg = load_config()
            phys_pubs, ebook_pubs, def_target = _routing_cfg(cfg)
            # 寫入前統一出版社名稱、清理 ISBN 並確認分流目標（優先序：單筆切換 > 系列釘選 > 舊書習慣 > 出版社規則）
            state = storage.get_kv("sheet_state") or {}
            series_history_targets = build_series_history_targets(state)
            for b in selected:
                b["publisher"] = normalize_publisher(b.get("publisher", ""))
                b["isbn"] = normalize_isbn(str(b.get("isbn") or ""))
                if b.get("target_sheet") not in ("physical", "ebook"):
                    tgt, _ = _resolve_book_target(
                        cfg,
                        b["publisher"],
                        title=b.get("title", ""),
                        series_name=b.get("series_name", ""),
                        series_key=b.get("series_key", ""),
                        history_targets=series_history_targets,
                    )
                    b["target_sheet"] = tgt

            if _can_use_local_first(state, explicit=bool(data.get("local_first"))):
                today_s = datetime.now().strftime("%Y-%m-%d")
                res = _local_add_wishlist_rows(
                    state,
                    selected,
                    target_sheet=target_sheet,
                    today_str=today_s,
                    force_allow_duplicates=force_allow_duplicates,
                )
                _save_sheet_state_with_meta(state)
                op = sync_engine.enqueue({
                    "op": "upsert",
                    "sheet_type": target_sheet if target_sheet in ("physical", "ebook") else "auto",
                    "target_sheet": target_sheet,
                    "books": selected,
                    "force_allow_duplicates": force_allow_duplicates,
                    "orig_title": str(selected[0].get("title") or "") if selected else "",
                })
                latest = storage.get_kv("latest_fetch")
                if latest and latest.get("books"):
                    items = [BookItem.from_raw(b, physical_publishers=phys_pubs) for b in latest["books"]]
                    index = _build_index_for_cfg(cfg, state, storage.get_kv("legacy_data"))
                    latest["books"] = [b.to_dict() for b in annotate_new_books(items, index)]
                    storage.set_kv("latest_fetch", latest)
                logger.success(
                    "BOOKS",
                    "books.submit.local",
                    f"⚡ 本機秒寫入待購書單：新增 {res['added']} 本（實體 {res['physical_added']}／電子書 {res['ebook_added']}），略過重複 {res['skipped']} 本（排隊同步雲端）",
                )
                return jsonify({"ok": True, "local_first": True, "op_id": op["op_id"], "result": res, "sync_status": sync_engine.get_status()})

            gas = get_gas()
            res = gas.add_books(
                selected,
                target_sheet=target_sheet,
                force_allow_duplicates=force_allow_duplicates,
            )
            state = gas.get_state()
            storage.set_kv("sheet_state", state)
            latest = storage.get_kv("latest_fetch")
            if latest and latest.get("books"):
                items = [BookItem.from_raw(b, physical_publishers=phys_pubs) for b in latest["books"]]
                index = _build_index_for_cfg(cfg, state, storage.get_kv("legacy_data"))
                latest["books"] = [b.to_dict() for b in annotate_new_books(items, index)]
                storage.set_kv("latest_fetch", latest)
            logger.success(
                "BOOKS",
                "books.submit.done",
                f"寫入試算表完成：新增 {res.get('added', 0)} 本（實體 {res.get('physical_added', 0)}／電子書 {res.get('ebook_added', 0)}），略過重複 {res.get('skipped', 0)} 本",
            )
            return jsonify({"ok": True, "result": res})
        except GasClientError as exc:
            logger.error("BOOKS", "books.submit.error", f"寫入試算表失敗：{exc}")
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/books/dismiss", methods=["POST"])
    def api_dismiss_books():
        data = request.get_json(force=True) or {}
        items = data.get("items") or []
        count = storage.dismiss_books(items)
        return jsonify({"ok": True, "dismissed": count})

    @app.route("/api/books/clear_dismissed", methods=["POST"])
    def api_clear_dismissed():
        storage.clear_dismissed()
        return jsonify({"ok": True})

    # ==================== 試算表整理、轉移、舊表匯入與追蹤系列 ====================
    @app.route("/api/sheet/cached_state", methods=["GET"])
    def api_sheet_cached_state():
        """毫秒級回傳本機 SQLite 試算表快取，讓「待購買清單」、「已購買清單」與「藏書書架牆」一開啟就能立即顯示。"""
        gas = get_gas()
        state = _enrich_state_rows_with_covers(storage.get_kv("sheet_state") or {})
        tracked_summary = []
        if state:
            try:
                index = _build_index_for_cfg(load_config(), state, storage.get_kv("legacy_data"))
                tracked_summary = index["tracked_list"]
            except Exception:
                tracked_summary = []
        return jsonify({
            "ok": True,
            "configured": gas.is_configured(),
            "cached": bool(state),
            "state": state,
            "sheet_synced_at": storage.get_kv("sheet_state_synced_at") or "",
            "sheet_revision": int(state.get("revision") or 0),
            "protection_enabled": bool(state.get("protection_enabled", False)),
            "sync_status": sync_engine.get_status(),
            "tracked_summary": tracked_summary,
            "series_history_targets": _get_series_history_targets_cached(state),
        })

    @app.route("/api/sheet/sync_if_changed", methods=["POST"])
    def api_sheet_sync_if_changed():
        """v3.0.2 / v4.0.0 / v5.0.10：極輕量雲端版本戳比對 — 雲端無變動時 0 全表下載，且背景推送中採非阻塞快返。"""
        data = request.get_json(silent=True) or {}
        force_chk = bool(data.get("force_check", True))
        max_age = float(data.get("max_age_sec", 15.0))
        if not force_chk and (sync_engine.is_flushing() or sync_engine.has_pending()):
            cached_now = storage.get_kv("sheet_state") or {}
            return jsonify({
                "ok": True,
                "changed": False,
                "flushing": True,
                "revision": int(cached_now.get("revision") or 0),
                "sheet_synced_at": storage.get_kv("sheet_state_synced_at") or "",
                "sync_status": sync_engine.get_status(),
            })
        state, changed, rev = ensure_sheet_state_fresh(max_check_age_sec=max_age, force_check=force_chk)
        out: Dict[str, Any] = {
            "ok": True,
            "changed": changed,
            "flushing": False,
            "revision": rev,
            "sheet_synced_at": storage.get_kv("sheet_state_synced_at") or "",
            "sync_status": sync_engine.get_status(),
        }
        if changed:
            _enrich_state_rows_with_covers(state)
            cfg_cur = load_config()
            legacy_now = storage.get_kv("legacy_data") or {}
            index = _build_index_for_cfg(cfg_cur, state, legacy_now)
            out["state"] = state
            out["tracked_summary"] = index["tracked_list"]
            out["series_history_targets"] = _get_series_history_targets_cached(state)
        return jsonify(out)

    @app.route("/api/sheet/state", methods=["GET"])
    def api_sheet_state():
        gas = get_gas()
        if not gas.is_configured():
            cached = _enrich_state_rows_with_covers(storage.get_kv("sheet_state") or {})
            return jsonify({
                "ok": True,
                "configured": False,
                "state": cached,
                "sheet_synced_at": storage.get_kv("sheet_state_synced_at") or "",
                "sheet_revision": int(cached.get("revision") or 0),
                "protection_enabled": bool(cached.get("protection_enabled", False)),
                "sync_status": sync_engine.get_status(),
                "series_history_targets": build_series_history_targets(cached),
            })
        try:
            # v4.3.3 防呆補強 ①（先推再拉）：拉取雲端前必先沖刷 Outbox，若離線推不出去絕不覆蓋本機未送出資料！
            if sync_engine.has_pending() or sync_engine.is_flushing():
                fl = sync_engine.flush_before_pull_or_heavy_op(wait_timeout=10.0)
                if not fl.get("ok") or sync_engine.has_pending():
                    cached = _enrich_state_rows_with_covers(storage.get_kv("sheet_state") or {})
                    cfg_cur = load_config()
                    index = _build_index_for_cfg(cfg_cur, cached, storage.get_kv("legacy_data") or {})
                    return jsonify({
                        "ok": True,
                        "configured": True,
                        "protected_local_pending": True,
                        "flush_warning": fl.get("error") or "本機尚有待上傳變更未能連線推送，已保留本機最新書單不覆蓋！",
                        "state": cached,
                        "sheet_synced_at": storage.get_kv("sheet_state_synced_at") or "",
                        "sheet_revision": int(cached.get("revision") or 0),
                        "protection_enabled": bool(cached.get("protection_enabled", False)),
                        "sync_status": sync_engine.get_status(),
                        "tracked_summary": index["tracked_list"],
                        "series_history_targets": build_series_history_targets(cached),
                    })
            fresh_cloud = gas.get_state()
            if sync_engine.has_pending():
                state = _enrich_state_rows_with_covers(storage.get_kv("sheet_state") or {})
            else:
                state = _enrich_state_rows_with_covers(_save_sheet_state_with_meta(fresh_cloud))
            cfg_cur = load_config()
            # v4.13.0 / v4.14.0：若試算表已有「同人社團」獨立分頁資料，雙向合併至本機 config
            cloud_circles = fresh_cloud.get("doujin_circles") if isinstance(fresh_cloud, dict) else None
            if isinstance(cloud_circles, list) and cloud_circles:
                try:
                    merged_dc, c_add, c_upd = merge_doujin_circle_records(
                        cfg_cur.get("doujin_circles") or [],
                        cloud_circles,
                        prefer_incoming_flags=True,
                    )
                    if c_add or c_upd:
                        cfg_cur = save_config({"doujin_circles": merged_dc})
                except Exception:
                    pass
            # v5.0.1（方案 B）：同步試算表後自動將新出現的作者／繪師／社團作者增量整合至創作人樞紐（嚴格跳過排除名單）
            try:
                from core.db.repositories.collection_repo import CollectionRepository as _CRepo
                sync_res_p = _CRepo().auto_sync_persons_from_library(state, cfg_cur.get("doujin_circles") or [])
                synced_v_now = int(storage.get_kv("collection_cloud_synced_schema_v") or 0)
                if synced_v_now < CURRENT_SCHEMA_VERSION or (sync_res_p.get("created") or sync_res_p.get("updated")):
                    _schedule_collection_cloud_sync("sheet_state_sync", delay_sec=5.0)
            except Exception:
                pass
            # 若設定了額外分頁歸類，同步背景抓取動態額外分頁內容
            extra_roles = cfg_cur.get("extra_sheet_roles") or {}
            need_extra = [k for k, v in extra_roles.items() if v in ("tracking_only", "wishlist", "purchased")]
            legacy_now = storage.get_kv("legacy_data") or {}
            if need_extra:
                try:
                    ex_res = gas.read_extra_sheets(need_extra)
                    if isinstance(ex_res, dict) and isinstance(ex_res.get("extra_sheets"), dict):
                        legacy_now["extra_sheets"] = ex_res["extra_sheets"]
                        storage.set_kv("legacy_data", legacy_now)
                except Exception:
                    pass
            index = _build_index_for_cfg(cfg_cur, state, legacy_now)
            return jsonify({
                "ok": True,
                "configured": True,
                "state": state,
                "sheet_synced_at": storage.get_kv("sheet_state_synced_at") or "",
                "sheet_revision": int(state.get("revision") or 0),
                "protection_enabled": bool(state.get("protection_enabled", False)),
                "sync_status": sync_engine.get_status(),
                "tracked_summary": index["tracked_list"],
                "series_history_targets": build_series_history_targets(state),
            })
        except GasClientError as exc:
            return jsonify({"ok": False, "configured": True, "error": str(exc)}), 400

    @app.route("/api/sheet/revert_purchased", methods=["POST"])
    def api_sheet_revert_purchased():
        """將誤刷／誤移入「已購買清單(新)」的書籍一鍵退回原本的「待購買清單」或「電子書待購買清單」。"""
        data = request.get_json(force=True) or {}
        book_key = str(data.get("book_key") or "").strip()
        title = str(data.get("title") or "").strip()
        isbn = normalize_isbn(str(data.get("isbn") or ""))
        target_sheet = str(data.get("target_sheet") or "auto").strip().lower()
        scan_id = str(data.get("scan_id") or "").strip()
        if not (book_key or title or isbn):
            return jsonify({"ok": False, "error": "缺少書籍辨識資訊（book_key / title / isbn）"}), 400
        try:
            cfg = load_config()
            phys_pubs, ebook_pubs, def_target = _routing_cfg(cfg)
            state = storage.get_kv("sheet_state") or {}
            if _can_use_local_first(state, explicit=bool(data.get("local_first"))):
                pur_rows = state.get("purchased") or []
                kept_pur = []
                reverted_row = None
                for r in pur_rows:
                    rk = str(r.get("辨識鍵") or r.get("書名") or "").strip()
                    ri = normalize_isbn(str(r.get("ISBN") or ""))
                    rt = str(r.get("書名") or "").strip()
                    is_match = (
                        (book_key and rk == book_key)
                        or (not reverted_row and isbn and ri == isbn)
                        or (not reverted_row and title and rt == title)
                    )
                    if is_match and reverted_row is None:
                        reverted_row = dict(r)
                    else:
                        kept_pur.append(r)
                if reverted_row is None:
                    return jsonify({"ok": False, "error": "在本機「已購買清單(新)」中找不到這本書（可能已退回或刪除，請重新同步試算表）"}), 404
                state["purchased"] = kept_pur
                wl_row = dict(reverted_row)
                wl_row.pop("購買日期", None)
                wl_row["已購買"] = False
                if target_sheet in ("physical", "ebook"):
                    is_phys = (target_sheet == "physical")
                else:
                    mt_r = str(reverted_row.get("載體類型") or "").strip()
                    if mt_r == "實體書":
                        is_phys = True
                    elif mt_r == "電子書":
                        is_phys = False
                    else:
                        pub_r = normalize_publisher(str(reverted_row.get("出版社") or ""))
                        is_phys = classify_purchase_target(pub_r, phys_pubs, ebook_pubs, def_target) == "physical"
                dest_name = "待購買清單" if is_phys else "電子書待購買清單"
                if is_phys:
                    wl_row["載體類型"] = "實體書"
                    wl_row["備註"] = re.sub(r"^\[電子書\]\s*", "", str(wl_row.get("備註") or "")).strip()
                    state.setdefault("wishlist", []).append(wl_row)
                else:
                    wl_row["載體類型"] = "電子書"
                    state.setdefault("ebook_wishlist", []).append(wl_row)
                _save_sheet_state_with_meta(state)
                op = sync_engine.enqueue({
                    "op": "revert",
                    "sheet_type": "purchased",
                    "book_key": book_key or str(reverted_row.get("辨識鍵") or ""),
                    "orig_title": title or str(reverted_row.get("書名") or ""),
                    "orig_isbn": isbn or normalize_isbn(str(reverted_row.get("ISBN") or "")),
                    "record_id": str(reverted_row.get("系統ID") or ""),
                    "target_sheet": target_sheet if target_sheet in ("physical", "ebook", "auto") else "auto",
                    "physical_publishers": phys_pubs,
                    "ebook_publishers": ebook_pubs,
                    "default_target_sheet": def_target,
                })
                if scan_id:
                    barcode_scanner.patch_scan_result(
                        scan_id,
                        {
                            "status": "reverted",
                            "reverted": True,
                            "message": f"↩️ 已誤刷復原！退回「{dest_name}」（排隊同步雲端）",
                        },
                    )
                logger.success(
                    "BARCODE",
                    "sheet.revert_purchased.local",
                    f"⚡ 本機秒退回待購：《{title or book_key}》→「{dest_name}」（排隊同步雲端）",
                )
                return jsonify({
                    "ok": True,
                    "local_first": True,
                    "op_id": op["op_id"],
                    "result": {"reverted": 1, "destination": dest_name},
                    "destination": dest_name,
                    "sync_status": sync_engine.get_status(),
                })

            gas = get_gas()
            res = gas.revert_purchased(
                book_keys=[book_key] if book_key else [],
                title=title,
                isbn=isbn,
                target_sheet=target_sheet if target_sheet in ("physical", "ebook", "auto") else "auto",
                physical_publishers=phys_pubs,
                ebook_publishers=ebook_pubs,
                default_target_sheet=def_target,
            )
            if not res.get("reverted"):
                return jsonify({"ok": False, "error": "在「已購買清單(新)」中找不到這本書（可能已退回或刪除，請重新同步試算表）"}), 404

            # 立即更新本機 SQLite 快取並背景校對雲端
            state = storage.get_kv("sheet_state") or {}
            pur_rows = state.get("purchased") or []
            kept_pur = []
            reverted_row = None
            for r in pur_rows:
                rk = str(r.get("辨識鍵") or r.get("書名") or "").strip()
                ri = normalize_isbn(str(r.get("ISBN") or ""))
                rt = str(r.get("書名") or "").strip()
                is_match = (
                    (book_key and rk == book_key)
                    or (not reverted_row and isbn and ri == isbn)
                    or (not reverted_row and title and rt == title)
                )
                if is_match and reverted_row is None:
                    reverted_row = dict(r)
                else:
                    kept_pur.append(r)
            state["purchased"] = kept_pur
            dest_name = str(res.get("destination") or "")
            if reverted_row is not None:
                wl_row = dict(reverted_row)
                wl_row.pop("購買日期", None)
                wl_row["已購買"] = False
                is_phys = (target_sheet == "physical") or ("待購買清單" in dest_name and "電子書" not in dest_name)
                if is_phys:
                    wl_row["備註"] = re.sub(r"^\[電子書\]\s*", "", str(wl_row.get("備註") or "")).strip()
                    state.setdefault("wishlist", []).append(wl_row)
                else:
                    state.setdefault("ebook_wishlist", []).append(wl_row)
            storage.set_kv("sheet_state", state)
            _schedule_bg_sheet_refresh()

            if scan_id:
                barcode_scanner.patch_scan_result(
                    scan_id,
                    {
                        "status": "reverted",
                        "reverted": True,
                        "message": f"↩️ 已誤刷復原！退回「{dest_name or '待購買清單'}」",
                    },
                )
            logger.success(
                "BARCODE",
                "sheet.revert_purchased",
                f"已將《{title or book_key}》從「已購買清單(新)」退回「{dest_name or '待購買清單'}」",
            )
            return jsonify({"ok": True, "result": res, "destination": dest_name or "待購買清單"})
        except GasClientError as exc:
            logger.error("BARCODE", "sheet.revert_fail", f"退回待購失敗：{exc}")
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/sheet/delete_book", methods=["POST"])
    def api_sheet_delete_book():
        """從待購買清單、電子書待購買清單或已購買清單(新)安全精準刪除單筆書籍（v3.0.4 單列指紋防誤傷）。"""
        data = request.get_json(force=True) or {}
        sheet_type = str(data.get("sheet_type") or "").strip().lower()
        if sheet_type not in ("physical", "ebook", "purchased"):
            return jsonify({"ok": False, "error": f"無效的分頁類型：{sheet_type}"}), 400
        book_key = str(data.get("book_key") or "").strip()
        title = str(data.get("title") or "").strip()
        isbn = normalize_isbn(str(data.get("isbn") or ""))
        try:
            row_num = int(data.get("row_num") or 0)
        except Exception:
            row_num = 0
        orig_date = str(data.get("orig_date") or "").strip()
        orig_price = data.get("orig_price")
        orig_note = str(data.get("orig_note") or "").strip()
        if not (book_key or title or isbn or row_num):
            return jsonify({"ok": False, "error": "缺少書籍辨識資訊"}), 400
        state = storage.get_kv("sheet_state") or {}
        pre_rev = int(state.get("revision") or 0)
        list_field = "wishlist" if sheet_type == "physical" else ("ebook_wishlist" if sheet_type == "ebook" else "purchased")
        cur_rows = list(state.get(list_field) or [])
        del_idx = -1
        if row_num >= 2:
            for i_r, r in enumerate(cur_rows):
                if int(r.get("_row") or 0) == row_num and (not title or str(r.get("書名") or "").strip() == title):
                    del_idx = i_r
                    break
        if del_idx < 0 and title and (orig_date or orig_note or isbn):
            for i_r, r in enumerate(cur_rows):
                if str(r.get("書名") or "").strip() != title:
                    continue
                r_date = str(r.get("購買日期" if sheet_type == "purchased" else "出版日") or "").strip()
                if orig_date and r_date != orig_date:
                    continue
                if isbn and normalize_isbn(str(r.get("ISBN") or "")) != isbn:
                    continue
                if orig_note and str(r.get("備註") or "").strip() != orig_note:
                    continue
                del_idx = i_r
                break
        if del_idx < 0:
            for i_r, r in enumerate(cur_rows):
                rk = str(r.get("辨識鍵") or r.get("書名") or "").strip()
                ri = normalize_isbn(str(r.get("ISBN") or ""))
                rt = str(r.get("書名") or "").strip()
                if (book_key and rk == book_key) or (isbn and ri == isbn) or (title and rt == title):
                    del_idx = i_r
                    break
        deleted_row_snap = dict(cur_rows[del_idx]) if del_idx >= 0 else None

        if _can_use_local_first(state, explicit=bool(data.get("local_first"))) and del_idx >= 0:
            cur_rows.pop(del_idx)
            state[list_field] = cur_rows
            _save_sheet_state_with_meta(state)
            sheet_label = {"physical": "待購買清單", "ebook": "電子書待購買清單", "purchased": "已購買清單(新)"}[sheet_type]
            undo_id = ""
            if deleted_row_snap:
                u_rec = _push_undo_snapshot(
                    op_type="delete",
                    label=f"🗑️ 刪除單筆書籍（{sheet_label}）",
                    summary=f"《{title or book_key}》",
                    restore_rows=[{"sheet_type": sheet_type, "row": deleted_row_snap}],
                )
                undo_id = u_rec["id"]
            op = sync_engine.enqueue({
                "op": "delete",
                "sheet_type": sheet_type,
                "record_id": str((deleted_row_snap or {}).get("系統ID") or data.get("record_id") or ""),
                "book_key": book_key or str((deleted_row_snap or {}).get("辨識鍵") or ""),
                "orig_title": title or str((deleted_row_snap or {}).get("書名") or ""),
                "orig_isbn": isbn or normalize_isbn(str((deleted_row_snap or {}).get("ISBN") or "")),
                "row_num": row_num,
                "orig_date": orig_date,
                "orig_price": orig_price if orig_price not in (None, "") else "",
                "orig_note": orig_note,
                "rollback_row": deleted_row_snap,
            })
            logger.warn("BOOKS", "sheet.delete_book.local", f"⚡ 本機秒移除單筆（{sheet_label}）：《{title or book_key}》（排隊同步雲端，可透過還原中心救回）")
            return jsonify({
                "ok": True,
                "local_first": True,
                "op_id": op["op_id"],
                "result": {"deleted": 1, "sheet": sheet_label},
                "sheet": sheet_label,
                "undo_id": undo_id,
                "sync_status": sync_engine.get_status(),
            })

        try:
            gas = get_gas()
            res = gas.delete_books(
                sheet_type=sheet_type,
                book_keys=[book_key] if book_key else [],
                titles=[title] if title else [],
                isbns=[isbn] if isbn else [],
                row_num=row_num,
                orig_date=orig_date,
                orig_price=orig_price if orig_price not in (None, "") else "",
                orig_note=orig_note,
                single_only=True,
            )
            if not res.get("deleted"):
                return jsonify({"ok": False, "error": "在目標分頁找不到這本書（可能已移除，請重新同步試算表）"}), 404

            # 立即更新本機 SQLite 快取並寫入還原點（可一鍵救回誤刪書籍）
            if del_idx >= 0:
                cur_rows.pop(del_idx)
            state[list_field] = cur_rows
            if isinstance(res, dict) and res.get("revision"):
                state["revision"] = res["revision"]
            _save_sheet_state_with_meta(state)
            undo_id = ""
            if deleted_row_snap:
                u_rec = _push_undo_snapshot(
                    op_type="delete",
                    label=f"🗑️ 刪除單筆書籍（{res.get('sheet') or sheet_type}）",
                    summary=f"《{title or book_key}》",
                    restore_rows=[{"sheet_type": sheet_type, "row": deleted_row_snap}],
                )
                undo_id = u_rec["id"]
            _schedule_bg_sheet_refresh()

            sheet_label = res.get("sheet") or sheet_type
            logger.warn("BOOKS", "sheet.delete_book", f"已從「{sheet_label}」精準移除單筆：《{title or book_key}》（可透過還原中心救回）")
            return jsonify({"ok": True, "result": res, "sheet": sheet_label, "undo_id": undo_id})
        except GasClientError as exc:
            reconcile = _reconcile_after_write_error(get_gas(), pre_rev, f"刪除《{title or book_key}》")
            logger.error("BOOKS", "sheet.delete_fail", f"移除書籍失敗：{exc}", reconcile.get("message", ""))
            return jsonify({"ok": False, "error": str(exc), "reconcile": reconcile}), 400

    def _refresh_cover_after_book_update(
        state_obj: Dict[str, Any],
        *,
        record_id: str,
        orig_book_key: str,
        orig_title: str,
        orig_isbn: str,
        orig_url: str,
        new_book_key: str,
        new_title: str,
        new_isbn: str,
        new_url: str,
    ) -> Dict[str, Any]:
        """v4.1.1：單筆編輯修改「商品連結」或「ISBN」後，立即解除冷卻並自動刷新／遷移本機永久封面。"""
        n_orig_isbn = normalize_isbn(orig_isbn)
        n_new_isbn = normalize_isbn(new_isbn)
        o_url = str(orig_url or "").strip()
        n_url = str(new_url or "").strip()
        url_changed = bool(n_url and n_url != o_url)
        isbn_changed = bool(n_new_isbn != n_orig_isbn)
        if not url_changed and not isbn_changed:
            return {"refreshed": False, "local_cover_url": "", "source": ""}

        old_ckey = cover_key_for_book(isbn=n_orig_isbn, book_key=orig_book_key, title=orig_title, record_id=record_id)
        new_ckey = cover_key_for_book(isbn=n_new_isbn, book_key=new_book_key, title=new_title, record_id=record_id)

        # 解除 30 天滴灌冷卻，避免曾查失敗的舊書被鎖死
        try:
            cd_map = dict(storage.get_kv("drip_cooldown") or {})
            changed_cd = False
            for k_rm in (old_ckey, new_ckey):
                if k_rm and k_rm in cd_map:
                    cd_map.pop(k_rm, None)
                    changed_cd = True
            if changed_cd:
                storage.set_kv("drip_cooldown", cd_map)
        except Exception:
            pass

        custom_keys = list(storage.get_kv("custom_cover_keys") or [])

        def _commit_cover_meta(resolved_img: str) -> None:
            if not resolved_img:
                return
            cov_map = state_obj.setdefault("cover_urls", {})
            if record_id:
                cov_map[record_id] = resolved_img
            if n_new_isbn:
                cov_map[n_new_isbn] = resolved_img
            if new_book_key:
                cov_map[new_book_key] = resolved_img
            storage.set_kv("sheet_state", state_obj)
            if get_gas().is_configured():
                sync_engine.enqueue_cover_urls(
                    [{
                        "record_id": record_id,
                        "book_key": new_book_key,
                        "isbn": n_new_isbn,
                        "title": new_title,
                        "cover_url": resolved_img,
                    }],
                    reason="book_update_cover",
                )

        # 1. 商品連結有更新：優先直接從新商品頁擷取主封面並覆蓋本機 WebP
        if url_changed and n_url.startswith(("http://", "https://")):
            local_url, resolved_img = save_cover_from_url_or_page(
                n_url,
                new_ckey,
                isbn=n_new_isbn,
                book_key=new_book_key,
                title=new_title,
                record_id=record_id,
                overwrite=True,
                timeout=8,
            )
            if local_url:
                if new_ckey and new_ckey not in custom_keys:
                    custom_keys.append(new_ckey)
                    storage.set_kv("custom_cover_keys", custom_keys)
                _commit_cover_meta(resolved_img)
                logger.success("MEDIA", "cover.refresh.on_edit_url", f"🖼️ 偵測到更新商品連結，已自動刷新《{new_title or new_ckey}》封面")
                return {"refreshed": True, "local_cover_url": local_url, "source": "product_url"}

        # 2. 僅修改 ISBN（且舊鍵已有手動替換／鎖定封面）：安全遷移至新 ISBN 鍵避免封面脫鉤
        if isbn_changed and old_ckey and new_ckey and old_ckey != new_ckey and old_ckey in custom_keys and not url_changed:
            migrated = migrate_local_cover(old_ckey, new_ckey, overwrite=True)
            if migrated:
                if new_ckey not in custom_keys:
                    custom_keys.append(new_ckey)
                    storage.set_kv("custom_cover_keys", custom_keys)
                cov_map = state_obj.setdefault("cover_urls", {})
                old_img = cov_map.get(record_id) or cov_map.get(n_orig_isbn) or cov_map.get(orig_book_key) or ""
                if old_img and n_new_isbn:
                    cov_map[n_new_isbn] = old_img
                    storage.set_kv("sheet_state", state_obj)
                return {"refreshed": True, "local_cover_url": migrated, "source": "migrated_custom"}

        # 3. ISBN 有更新且有新 ISBN：先嘗試商品連結（若有），否則直接以新 ISBN 精準查圖
        if isbn_changed and n_new_isbn:
            if n_url.startswith(("http://", "https://")):
                local_url, resolved_img = save_cover_from_url_or_page(
                    n_url,
                    new_ckey,
                    isbn=n_new_isbn,
                    book_key=new_book_key,
                    title=new_title,
                    record_id=record_id,
                    overwrite=True,
                    timeout=8,
                )
                if local_url:
                    _commit_cover_meta(resolved_img)
                    logger.success("MEDIA", "cover.refresh.on_edit_isbn_url", f"🖼️ 更新 ISBN 後已依商品連結刷新《{new_title or new_ckey}》封面")
                    return {"refreshed": True, "local_cover_url": local_url, "source": "product_url"}
            try:
                cfg_cur = load_config()
                res = lookup_barcode_online(n_new_isbn, n_new_isbn, cfg_cur, compare_all=False)
                cands = res.get("candidates") or []
                for c in cands:
                    im = str(c.get("image_url") or "").strip()
                    if not im or is_placeholder_cover(im):
                        continue
                    local_url, resolved_img = save_cover_from_url_or_page(
                        im,
                        new_ckey,
                        isbn=n_new_isbn,
                        book_key=new_book_key,
                        title=new_title,
                        record_id=record_id,
                        overwrite=True,
                        timeout=8,
                    )
                    if local_url:
                        _commit_cover_meta(resolved_img or im)
                        logger.success("MEDIA", "cover.refresh.on_edit_isbn", f"🖼️ 偵測到更新 ISBN（{n_new_isbn}），已自動抓回《{new_title or new_ckey}》新封面")
                        return {"refreshed": True, "local_cover_url": local_url, "source": "isbn_lookup"}
                for c in cands[:2]:
                    cu = str(c.get("url") or "").strip()
                    if not cu.startswith(("http://", "https://")):
                        continue
                    local_url, resolved_img = save_cover_from_url_or_page(
                        cu,
                        new_ckey,
                        isbn=n_new_isbn,
                        book_key=new_book_key,
                        title=new_title,
                        record_id=record_id,
                        overwrite=True,
                        timeout=8,
                    )
                    if local_url:
                        _commit_cover_meta(resolved_img)
                        logger.success("MEDIA", "cover.refresh.on_edit_isbn_page", f"🖼️ 偵測到更新 ISBN（{n_new_isbn}），已由書店詳情頁刷新《{new_title or new_ckey}》封面")
                        return {"refreshed": True, "local_cover_url": local_url, "source": "isbn_lookup"}
            except Exception:
                pass

        return {"refreshed": False, "local_cover_url": "", "source": ""}

    @app.route("/api/sheet/update_book", methods=["POST"])
    def api_sheet_update_book():
        """單筆即時編輯待購買／電子書待購／已購買清單的完整 23 欄（支援 Local-First 毫秒寫入與防抖批次同步）。"""
        data = request.get_json(force=True) or {}
        sheet_type = str(data.get("sheet_type") or "").strip().lower()
        if sheet_type not in ("physical", "ebook", "purchased"):
            return jsonify({"ok": False, "error": f"無效的分頁類型：{sheet_type}"}), 400
        book_key = str(data.get("book_key") or "").strip()
        orig_title = str(data.get("orig_title") or "").strip()
        orig_isbn = normalize_isbn(str(data.get("orig_isbn") or ""))
        record_id = str(data.get("record_id") or "").strip()
        updates = data.get("updates") or {}
        if not isinstance(updates, dict) or not (record_id or book_key or orig_title or orig_isbn):
            return jsonify({"ok": False, "error": "缺少書籍辨識資訊或更新欄位"}), 400
        state = storage.get_kv("sheet_state") or {}
        pre_rev = int(state.get("revision") or 0)
        list_field = "wishlist" if sheet_type == "physical" else ("ebook_wishlist" if sheet_type == "ebook" else "purchased")
        col_map = {
            "purchased_date": "購買日期",
            "title": "書名",
            "volume_label": "集數",
            "edition": "版本",
            "author": "作者",
            "illustrator": "繪師",
            "publisher": "出版社",
            "publish_date": "出版日",
            "list_price": "定價",
            "sale_price": "優惠價",
            "store": "書店來源",
            "url": "連結",
            "note": "備註",
            "media_type": "載體類型",
            "read_status": "閱讀進度",
            "rating": "個人評分",
            "location": "書櫃位置",
            "condition": "書況",
            "loan_status": "借閱狀態",
            "circle": "社團",
            "isbn": "ISBN",
            "book_key": "辨識鍵",
            "series_name": "系列名",
            "signed_book": "簽名書",
            "completed_book": "完結",
            "work_group": "作品群組",
        }
        orig_row_snap = None
        matched_row = None
        for r in (state.get(list_field) or []):
            rid = str(r.get("系統ID") or "").strip()
            rk = str(r.get("辨識鍵") or r.get("書名") or "").strip()
            ri = normalize_isbn(str(r.get("ISBN") or ""))
            rt = str(r.get("書名") or "").strip()
            if (record_id and rid == record_id) or (book_key and rk == book_key) or (orig_isbn and ri == orig_isbn) or (orig_title and rt == orig_title):
                orig_row_snap = dict(r)
                matched_row = r
                if not record_id and rid:
                    record_id = rid
                break

        orig_url_snap = str((orig_row_snap or {}).get("連結") or "").strip()
        orig_isbn_snap = normalize_isbn(str((orig_row_snap or {}).get("ISBN") or orig_isbn))
        if "book_category" in updates:
            bc_val = str(updates.pop("book_category") or "").strip().lower()
            base_note = str(updates.get("note") if "note" in updates else ((orig_row_snap or {}).get("備註") or ""))
            updates["note"] = update_book_note_tags(base_note, book_category=("" if bc_val in ("", "auto") else bc_val))
        new_url_val = str(updates.get("url") if "url" in updates else orig_url_snap).strip()
        new_isbn_val = normalize_isbn(str(updates.get("isbn") if "isbn" in updates else orig_isbn_snap))
        new_title_val = str(updates.get("title") or orig_title or "").strip()
        new_bk_val = str(updates.get("book_key") or book_key or new_title_val).strip()

        # v5.0.15：透過統一旗標註冊表（BOOK_FLAG_FIELDS）處理簽名書／完結卷正規化與自動鎖存
        flag_upd_edit, _ = resolve_book_flag_updates(
            existing_row=matched_row,
            orig_title=orig_title,
            new_title=new_title_val,
            incoming=updates,
            auto_lock=True,
        )
        updates.update(flag_upd_edit)
        use_local_first = (
            bool(data.get("local_first"))
            or (sync_engine.is_enabled() and is_gas_v4_compatible(str(state.get("version") or "")))
        )
        if use_local_first and matched_row is not None:
            for k, cname in col_map.items():
                if k in updates:
                    matched_row[cname] = updates[k]
            _save_sheet_state_with_meta(state)
            if orig_row_snap:
                rev_fields = {k: orig_row_snap.get(cname, "") for k, cname in col_map.items() if k in updates}
                if rev_fields:
                    _push_undo_snapshot(
                        op_type="edit",
                        label="✏️ 單筆編輯書籍",
                        summary=f"《{orig_title or book_key}》",
                        revert_updates=[{
                            "sheet_type": sheet_type,
                            "record_id": record_id,
                            "book_key": new_bk_val,
                            "orig_title": new_title_val,
                            "orig_isbn": new_isbn_val,
                            "updates": rev_fields,
                        }],
                    )
            op = sync_engine.enqueue({
                "op": "patch",
                "sheet_type": sheet_type,
                "record_id": record_id,
                "book_key": book_key,
                "orig_title": orig_title,
                "orig_isbn": orig_isbn,
                "updates": updates,
            })
            # v5.0.10：單筆編輯若異動 AB 作品群組，同步回寫 SeriesRepository 確保與系列關係中心 100% 一致
            if "work_group" in updates:
                try:
                    from core.db.repositories.series_repo import SeriesRepository as _SRepoUpd
                    wg_val = str(updates.get("work_group") or "").strip()
                    ser_for_wg = str(
                        updates.get("series_name")
                        or (matched_row.get("系列名") if matched_row else "")
                        or parse_book_title(new_title_val or orig_title).series_name
                    ).strip()
                    if ser_for_wg:
                        s_repo = _SRepoUpd()
                        if wg_val:
                            grp_u = s_repo.upsert_group(wg_val)
                            rel_code, _ = RuleEngine.series.detect_relation_type(ser_for_wg)
                            s_repo.set_series_relation(
                                ser_for_wg,
                                group_id=grp_u["group_id"],
                                relation_type=rel_code,
                                sort_order=0 if rel_code == "main" else 1,
                            )
                        else:
                            s_repo.set_series_relation(ser_for_wg, group_id="", relation_type="main", sort_order=0)
                except Exception as wg_exc:
                    logger.warn("SERIES", "sheet.update_book.work_group_sync_warn", f"單筆編輯同步作品群組關聯失敗：{wg_exc}")

            # v5.0.10（紅線 #4）：改動 ISBN 或商品連結時：
            # - 若僅改 ISBN 且本機已有手動鎖定封面，純本機檔案複製 < 1ms 立即完成不脫鉤；
            # - 凡需連網抓圖者一律交由 JobManager 背景執行，絕不阻塞儲存按鈕！
            url_changed_flag = bool(new_url_val and new_url_val != orig_url_snap)
            isbn_changed_flag = bool(new_isbn_val != orig_isbn_snap)
            cov_res_fast: Dict[str, Any] = {"refreshed": False, "local_cover_url": "", "source": ""}
            need_cov_bg = False
            cover_job_id = ""
            if url_changed_flag or isbn_changed_flag:
                old_ck = cover_key_for_book(isbn=orig_isbn_snap, book_key=book_key, title=orig_title, record_id=record_id)
                new_ck = cover_key_for_book(isbn=new_isbn_val, book_key=new_bk_val, title=new_title_val, record_id=record_id)
                custom_ks = list(storage.get_kv("custom_cover_keys") or [])
                if (not url_changed_flag) and old_ck and new_ck and old_ck != new_ck and (old_ck in custom_ks) and resolve_local_cover_path(old_ck):
                    mig_u = migrate_local_cover(old_ck, new_ck, overwrite=True)
                    if mig_u:
                        if new_ck not in custom_ks:
                            custom_ks.append(new_ck)
                            storage.set_kv("custom_cover_keys", custom_ks)
                        cov_res_fast = {"refreshed": True, "local_cover_url": mig_u, "source": "migrated_custom"}
                else:
                    need_cov_bg = True
                    def _job_refresh_single_cover(_h):
                        st_live = storage.get_kv("sheet_state") or {}
                        c_res = _refresh_cover_after_book_update(
                            st_live,
                            record_id=record_id,
                            orig_book_key=book_key,
                            orig_title=orig_title,
                            orig_isbn=orig_isbn_snap,
                            orig_url=orig_url_snap,
                            new_book_key=new_bk_val,
                            new_title=new_title_val,
                            new_isbn=new_isbn_val,
                            new_url=new_url_val,
                        )
                        if c_res.get("refreshed"):
                            _bump_local_data_seq()
                        return c_res

                    j_sub = job_manager.submit(
                        kind="cover_refresh_single",
                        label=f"刷新單書封面：《{new_title_val or book_key}》",
                        fn=_job_refresh_single_cover,
                        module="MEDIA",
                    )
                    cover_job_id = str((j_sub.get("job") or {}).get("job_id") or "")
            logger.success("BOOKS", "sheet.update_book.local", f"⚡ 本機即時儲存：《{new_title_val or book_key}》（排隊批次同步雲端）")
            return jsonify({
                "ok": True,
                "local_first": True,
                "op_id": op["op_id"],
                "sync_status": sync_engine.get_status(),
                "cover_refreshed": bool(cov_res_fast.get("refreshed")),
                "cover_refresh_queued": need_cov_bg,
                "cover_job_id": cover_job_id,
                "local_cover_url": cov_res_fast.get("local_cover_url") or "",
                "cover_source": cov_res_fast.get("source") or "",
            })

        try:
            gas = get_gas()
            upd_kw: Dict[str, Any] = {
                "sheet_type": sheet_type,
                "book_key": book_key,
                "orig_title": orig_title,
                "orig_isbn": orig_isbn,
                "updates": updates,
            }
            if record_id:
                upd_kw["record_id"] = record_id
            res = gas.update_book(**upd_kw)
            if not res.get("updated"):
                return jsonify({"ok": False, "error": "找不到該筆書籍（請先重新同步試算表）"}), 404

            # 立即更新本機快取並建立還原點
            if matched_row is not None:
                for k, cname in col_map.items():
                    if k in updates:
                        matched_row[cname] = updates[k]
            if isinstance(res, dict) and res.get("revision"):
                state["revision"] = res["revision"]
            _save_sheet_state_with_meta(state)
            if orig_row_snap:
                rev_fields = {k: orig_row_snap.get(cname, "") for k, cname in col_map.items() if k in updates}
                if rev_fields:
                    _push_undo_snapshot(
                        op_type="edit",
                        label="✏️ 單筆編輯書籍",
                        summary=f"《{orig_title or book_key}》",
                        revert_updates=[{
                            "sheet_type": sheet_type,
                            "record_id": record_id,
                            "book_key": new_bk_val,
                            "orig_title": new_title_val,
                            "orig_isbn": new_isbn_val,
                            "updates": rev_fields,
                        }],
                    )
            cov_res = _refresh_cover_after_book_update(
                state,
                record_id=record_id,
                orig_book_key=book_key,
                orig_title=orig_title,
                orig_isbn=orig_isbn_snap,
                orig_url=orig_url_snap,
                new_book_key=new_bk_val,
                new_title=new_title_val,
                new_isbn=new_isbn_val,
                new_url=new_url_val,
            )
            _schedule_bg_sheet_refresh()
            logger.success("BOOKS", "sheet.update_book", f"已更新書籍資料：《{new_title_val or book_key}》")
            return jsonify({
                "ok": True,
                "result": res,
                "cover_refreshed": bool(cov_res.get("refreshed")),
                "local_cover_url": cov_res.get("local_cover_url") or "",
                "cover_source": cov_res.get("source") or "",
            })
        except GasClientError as exc:
            reconcile = _reconcile_after_write_error(get_gas(), pre_rev, f"編輯《{orig_title or book_key}》")
            logger.error("BOOKS", "sheet.update_fail", f"更新書籍失敗：{exc}", reconcile.get("message", ""))
            return jsonify({"ok": False, "error": str(exc), "reconcile": reconcile}), 400

    @app.route("/api/sheet/lend_book", methods=["POST"])
    def api_sheet_lend_book():
        """標記已購買書籍「🤝 借出給誰」或「📥 已歸還」（v4.0.0 優先寫入獨立「借閱狀態」欄；舊版 GAS 仍自動相容備註欄）。"""
        data = request.get_json(force=True) or {}
        book_key = str(data.get("book_key") or "").strip()
        title = str(data.get("title") or "").strip()
        isbn = normalize_isbn(str(data.get("isbn") or ""))
        record_id = str(data.get("record_id") or "").strip()
        current_note = str(data.get("current_note") or "")
        borrower = str(data.get("borrower") or "").strip()
        lend_date = str(data.get("lend_date") or datetime.now().strftime("%Y-%m-%d")).strip()
        if not (record_id or book_key or title or isbn):
            return jsonify({"ok": False, "error": "缺少書籍辨識資訊"}), 400
        state = storage.get_kv("sheet_state") or {}
        pre_rev = int(state.get("revision") or 0)
        is_v4_cloud = is_gas_v4_compatible(str(state.get("version") or ""))
        loan_col_val = format_loan_column(borrower, lend_date)
        new_note = set_lending_tag(current_note, "", "") if is_v4_cloud else set_lending_tag(current_note, borrower, lend_date)

        matched_row = None
        orig_note_snap = current_note
        orig_loan_snap = ""
        for r in (state.get("purchased") or []):
            rid = str(r.get("系統ID") or "").strip()
            rk = str(r.get("辨識鍵") or r.get("書名") or "").strip()
            ri = normalize_isbn(str(r.get("ISBN") or ""))
            rt = str(r.get("書名") or "").strip()
            if (record_id and rid == record_id) or (book_key and rk == book_key) or (isbn and ri == isbn) or (title and rt == title):
                matched_row = r
                orig_note_snap = str(r.get("備註") or "")
                orig_loan_snap = str(r.get("借閱狀態") or "")
                if not record_id and rid:
                    record_id = rid
                break

        upd_payload: Dict[str, Any] = {"loan_status": loan_col_val} if is_v4_cloud else {"note": new_note}
        if is_v4_cloud and "[借出:" in orig_note_snap:
            upd_payload["note"] = set_lending_tag(orig_note_snap, "", "")

        if is_v4_cloud and sync_engine.is_enabled() and matched_row is not None:
            matched_row["借閱狀態"] = loan_col_val
            if "note" in upd_payload:
                matched_row["備註"] = upd_payload["note"]
            _save_sheet_state_with_meta(state)
            _push_undo_snapshot(
                op_type="edit",
                label="🤝 借出／歸還狀態更新",
                summary=f"《{title or book_key}》",
                revert_updates=[{
                    "sheet_type": "purchased",
                    "record_id": record_id,
                    "book_key": book_key,
                    "orig_title": title,
                    "orig_isbn": isbn,
                    "updates": {"loan_status": orig_loan_snap, "note": orig_note_snap},
                }],
            )
            op = sync_engine.enqueue({
                "op": "patch",
                "sheet_type": "purchased",
                "record_id": record_id,
                "book_key": book_key,
                "orig_title": title,
                "orig_isbn": isbn,
                "updates": upd_payload,
            })
            action_desc = f"借出給「{borrower}」（{lend_date}）" if borrower else "已標記歸還"
            logger.success("BOOKS", "sheet.lend_book", f"⚡ 借閱紀錄即時更新：《{title or book_key}》{action_desc}")
            return jsonify({"ok": True, "local_first": True, "op_id": op["op_id"], "loan_status": loan_col_val, "note": matched_row.get("備註", ""), "borrower": borrower, "lend_date": lend_date, "sync_status": sync_engine.get_status()})

        try:
            gas = get_gas()
            lend_kw: Dict[str, Any] = {
                "sheet_type": "purchased",
                "book_key": book_key,
                "orig_title": title,
                "orig_isbn": isbn,
                "updates": upd_payload,
            }
            if record_id:
                lend_kw["record_id"] = record_id
            res = gas.update_book(**lend_kw)
            if not res.get("updated"):
                return jsonify({"ok": False, "error": "在「已購買清單(新)」中找不到這本書"}), 404
            if matched_row is not None:
                if "loan_status" in upd_payload:
                    matched_row["借閱狀態"] = loan_col_val
                if "note" in upd_payload:
                    matched_row["備註"] = upd_payload["note"]
            if isinstance(res, dict) and res.get("revision"):
                state["revision"] = res["revision"]
            _save_sheet_state_with_meta(state)
            _push_undo_snapshot(
                op_type="edit",
                label="🤝 借出／歸還狀態更新",
                summary=f"《{title or book_key}》",
                revert_updates=[{
                    "sheet_type": "purchased",
                    "record_id": record_id,
                    "book_key": book_key,
                    "orig_title": title,
                    "orig_isbn": isbn,
                    "updates": {"loan_status": orig_loan_snap, "note": orig_note_snap} if is_v4_cloud else {"note": orig_note_snap},
                }],
            )
            _schedule_bg_sheet_refresh()
            action_desc = f"借出給「{borrower}」（{lend_date}）" if borrower else "已標記歸還"
            logger.success("BOOKS", "sheet.lend_book", f"借閱紀錄更新：《{title or book_key}》{action_desc}")
            return jsonify({"ok": True, "loan_status": loan_col_val, "note": new_note, "borrower": borrower, "lend_date": lend_date})
        except GasClientError as exc:
            reconcile = _reconcile_after_write_error(get_gas(), pre_rev, f"更新借閱《{title or book_key}》")
            logger.error("BOOKS", "sheet.lend_fail", f"更新借閱紀錄失敗：{exc}", reconcile.get("message", ""))
            return jsonify({"ok": False, "error": str(exc), "reconcile": reconcile}), 400

    @app.route("/api/sheet/move_wishlist", methods=["POST"])
    def api_sheet_move_wishlist():
        """將待購書籍在「實體待購買清單」⇄「電子書待購買清單」間一鍵互轉。"""
        data = request.get_json(force=True) or {}
        from_sheet = str(data.get("from_sheet") or "").strip().lower()
        to_sheet = str(data.get("to_sheet") or "").strip().lower()
        if from_sheet not in ("physical", "ebook") or to_sheet not in ("physical", "ebook") or from_sheet == to_sheet:
            return jsonify({"ok": False, "error": "來源與目標待購分頁參數無效"}), 400
        book_key = str(data.get("book_key") or "").strip()
        title = str(data.get("title") or "").strip()
        isbn = normalize_isbn(str(data.get("isbn") or ""))
        state = storage.get_kv("sheet_state") or {}
        pre_rev = int(state.get("revision") or 0)
        if _can_use_local_first(state, explicit=bool(data.get("local_first"))):
            src_field = "wishlist" if from_sheet == "physical" else "ebook_wishlist"
            dst_field = "wishlist" if to_sheet == "physical" else "ebook_wishlist"
            moved_row = None
            kept = []
            for r in (state.get(src_field) or []):
                rk = str(r.get("辨識鍵") or r.get("書名") or "").strip()
                ri = normalize_isbn(str(r.get("ISBN") or ""))
                rt = str(r.get("書名") or "").strip()
                if moved_row is None and ((book_key and rk == book_key) or (isbn and ri == isbn) or (title and rt == title)):
                    moved_row = dict(r)
                else:
                    kept.append(r)
            if moved_row is None:
                return jsonify({"ok": False, "error": "在本機待購書單找不到該筆書籍（請先重新同步試算表）"}), 404
            moved_row["載體類型"] = "電子書" if to_sheet == "ebook" else "實體書"
            state[src_field] = kept
            state.setdefault(dst_field, []).append(moved_row)
            _save_sheet_state_with_meta(state)
            _push_undo_snapshot(
                op_type="move",
                label="⇄ 單筆待購互轉分頁",
                summary=f"《{title or book_key}》→ {'電子書待購' if to_sheet == 'ebook' else '實體待購'}",
                revert_moves=[{
                    "from_sheet": to_sheet,
                    "to_sheet": from_sheet,
                    "items": [{"book_key": book_key, "title": title, "isbn": isbn}],
                }],
            )
            op = sync_engine.enqueue({
                "op": "move",
                "sheet_type": from_sheet,
                "from_sheet": from_sheet,
                "to_sheet": to_sheet,
                "record_id": str(moved_row.get("系統ID") or data.get("record_id") or ""),
                "book_key": book_key or str(moved_row.get("辨識鍵") or ""),
                "orig_title": title or str(moved_row.get("書名") or ""),
                "orig_isbn": isbn or normalize_isbn(str(moved_row.get("ISBN") or "")),
            })
            remember_series = bool(data.get("remember_series", False))
            saved_overrides = None
            if remember_series:
                series_val = str(data.get("series") or "").strip()
                if not series_val and title:
                    series_val = parse_book_title(title).series_name or title
                if series_val:
                    cfg_now = load_config()
                    ov_map = dict(cfg_now.get("series_target_overrides") or {})
                    ov_map[series_val] = to_sheet
                    saved_cfg = save_config({"series_target_overrides": ov_map})
                    saved_overrides = saved_cfg.get("series_target_overrides") or {}
                    logger.info(
                        "RULES",
                        "rules.series_target.set",
                        f"已同步釘選系列《{series_val}》後續一律改走「{'實體待購' if to_sheet == 'physical' else '電子書待購'}」",
                    )
            dest_label = "電子書待購買清單" if to_sheet == "ebook" else "待購買清單"
            logger.success("BOOKS", "sheet.move_wishlist.local", f"⚡ 本機秒搬移《{title or book_key}》至「{dest_label}」（排隊同步雲端）")
            resp_payload = {
                "ok": True,
                "local_first": True,
                "op_id": op["op_id"],
                "result": {"moved": 1, "destination": dest_label},
                "destination": dest_label,
                "sync_status": sync_engine.get_status(),
            }
            if saved_overrides is not None:
                resp_payload["series_target_overrides"] = saved_overrides
            return jsonify(resp_payload)

        try:
            gas = get_gas()
            res = gas.move_wishlist_target(
                from_sheet=from_sheet,
                to_sheet=to_sheet,
                book_key=book_key,
                title=title,
                isbn=isbn,
            )
            if not res.get("moved"):
                return jsonify({"ok": False, "error": "找不到該筆待購書籍（請先重新同步試算表）"}), 404

            src_field = "wishlist" if from_sheet == "physical" else "ebook_wishlist"
            dst_field = "wishlist" if to_sheet == "physical" else "ebook_wishlist"
            moved_row = None
            kept = []
            for r in (state.get(src_field) or []):
                rk = str(r.get("辨識鍵") or r.get("書名") or "").strip()
                ri = normalize_isbn(str(r.get("ISBN") or ""))
                rt = str(r.get("書名") or "").strip()
                if moved_row is None and ((book_key and rk == book_key) or (isbn and ri == isbn) or (title and rt == title)):
                    moved_row = dict(r)
                else:
                    kept.append(r)
            state[src_field] = kept
            if moved_row is not None:
                state.setdefault(dst_field, []).append(moved_row)
            if isinstance(res, dict) and res.get("revision"):
                state["revision"] = res["revision"]
            _save_sheet_state_with_meta(state)
            _push_undo_snapshot(
                op_type="move",
                label="⇄ 單筆待購互轉分頁",
                summary=f"《{title or book_key}》→ {'電子書待購' if to_sheet == 'ebook' else '實體待購'}",
                revert_moves=[{
                    "from_sheet": to_sheet,
                    "to_sheet": from_sheet,
                    "items": [{"book_key": book_key, "title": title, "isbn": isbn}],
                }],
            )
            remember_series = bool(data.get("remember_series", False))
            saved_overrides = None
            if remember_series:
                series_val = str(data.get("series") or "").strip()
                if not series_val and title:
                    series_val = parse_book_title(title).series_name or title
                if series_val:
                    cfg_now = load_config()
                    ov_map = dict(cfg_now.get("series_target_overrides") or {})
                    ov_map[series_val] = to_sheet
                    saved_cfg = save_config({"series_target_overrides": ov_map})
                    saved_overrides = saved_cfg.get("series_target_overrides") or {}
                    logger.info(
                        "RULES",
                        "rules.series_target.set",
                        f"已同步釘選系列《{series_val}》後續一律改走「{'實體待購' if to_sheet == 'physical' else '電子書待購'}」",
                    )
            _schedule_bg_sheet_refresh()
            dest_label = res.get("destination") or ("電子書待購買清單" if to_sheet == "ebook" else "待購買清單")
            logger.success("BOOKS", "sheet.move_wishlist", f"已將《{title or book_key}》移至「{dest_label}」")
            resp_payload = {"ok": True, "result": res, "destination": dest_label}
            if saved_overrides is not None:
                resp_payload["series_target_overrides"] = saved_overrides
            return jsonify(resp_payload)
        except GasClientError as exc:
            reconcile = _reconcile_after_write_error(get_gas(), pre_rev, f"搬移《{title or book_key}》")
            logger.error("BOOKS", "sheet.move_wishlist_fail", f"待購分頁搬移失敗：{exc}", reconcile.get("message", ""))
            return jsonify({"ok": False, "error": str(exc), "reconcile": reconcile}), 400

    @app.route("/api/sheet/batch_update_books", methods=["POST"])
    def api_sheet_batch_update_books():
        """v4.7.0：單次請求批次更新多筆書籍的分類／載體／閱讀進度／評分／書櫃／書況／出版社／作者／社團／系列名／版本等任意欄位。"""
        data = request.get_json(force=True) or {}
        sheet_type = str(data.get("sheet_type") or "purchased").strip().lower()
        items = data.get("items") or []
        read_status = data.get("read_status")
        rating = data.get("rating")
        location = data.get("location")
        condition = data.get("condition")
        media_type = data.get("media_type")
        book_category = data.get("book_category")
        apply_series_category = bool(data.get("apply_series_category"))
        publisher = data.get("publisher")
        author = data.get("author")
        illustrator = data.get("illustrator")
        circle = data.get("circle")
        series_name = data.get("series_name")
        edition = data.get("edition")
        signed_book = data.get("signed_book")
        completed_book = data.get("completed_book")
        if not items or not isinstance(items, list):
            return jsonify({"ok": False, "error": "請先勾選至少一本書籍"}), 400
        if book_category is not None:
            bc_raw = str(book_category).strip()
            bc_norm = normalize_book_category_value(bc_raw)
            if bc_raw and bc_raw.lower() not in ("", "auto") and not bc_norm:
                return jsonify({"ok": False, "error": f"無效的書籍分類：{book_category}"}), 400
            book_category = bc_norm or ("auto" if bc_raw.lower() == "auto" else "")

        state = storage.get_kv("sheet_state") or {}
        pre_rev = int(state.get("revision") or 0)
        list_key = "purchased" if sheet_type == "purchased" else ("ebook_wishlist" if sheet_type == "ebook" else "wishlist")
        rows = state.get(list_key) or []
        gas_items: List[Dict[str, Any]] = []
        revert_updates: List[Dict[str, Any]] = []
        touched_book_ov_keys: List[str] = []
        touched_series_names: List[str] = []

        batch_col_map = (
            ("note", "備註"),
            ("read_status", "閱讀進度"),
            ("rating", "個人評分"),
            ("location", "書櫃位置"),
            ("condition", "書況"),
            ("media_type", "載體類型"),
            ("circle", "社團"),
            ("publisher", "出版社"),
            ("author", "作者"),
            ("illustrator", "繪師"),
            ("series_name", "系列名"),
            ("edition", "版本"),
            ("signed_book", "簽名書"),
            ("completed_book", "完結"),
        )

        for it in items:
            if not isinstance(it, dict):
                continue
            rid_req = str(it.get("record_id") or "").strip()
            bk = str(it.get("book_key") or "").strip()
            ot = str(it.get("orig_title") or it.get("title") or "").strip()
            oi = normalize_isbn(str(it.get("orig_isbn") or it.get("isbn") or ""))
            cur_note = str(it.get("current_note") or "")
            matched_row = None
            for r in rows:
                rrid = str(r.get("系統ID") or "").strip()
                rk = str(r.get("辨識鍵") or r.get("書名") or "").strip()
                ri = normalize_isbn(str(r.get("ISBN") or ""))
                rt = str(r.get("書名") or "").strip()
                if (rid_req and rrid == rid_req) or (bk and rk == bk) or (oi and ri == oi) or (ot and rt == ot):
                    matched_row = r
                    if not cur_note:
                        cur_note = str(r.get("備註") or "")
                    break
            updates = dict(it.get("updates") or {})
            is_v4_cloud = is_gas_v4_compatible(str(state.get("version") or ""))
            if any(x is not None for x in (read_status, rating, location, condition)):
                if is_v4_cloud:
                    if read_status is not None:
                        _cn_read_map = {"unread": "未看", "reading": "閱讀中", "read": "已讀"}
                        rs_raw = str(read_status).strip()
                        updates["read_status"] = _cn_read_map.get(rs_raw.lower(), rs_raw)
                    if rating is not None:
                        updates["rating"] = rating
                    if location is not None:
                        updates["location"] = str(location).strip()
                    if condition is not None:
                        updates["condition"] = str(condition).strip()
                else:
                    cur_note = update_book_note_tags(
                        cur_note,
                        read_status=read_status,
                        rating=rating,
                        location=location,
                        condition=condition,
                    )
                    updates["note"] = cur_note
            if media_type is not None:
                mt_val = str(media_type).strip()
                if mt_val in ("實體書", "電子書", "實體+電子"):
                    updates["media_type"] = mt_val
            if publisher is not None:
                updates["publisher"] = normalize_publisher(str(publisher).strip())
            if author is not None:
                updates["author"] = str(author).strip()
            if illustrator is not None:
                updates["illustrator"] = str(illustrator).strip()
            if circle is not None:
                updates["circle"] = str(circle).strip()
            if series_name is not None:
                updates["series_name"] = str(series_name).strip()
            if edition is not None:
                ed_val = str(edition).strip()
                if ed_val:
                    updates["edition"] = ed_val
            if signed_book is not None:
                updates["signed_book"] = normalize_signed_flag(signed_book)
            if completed_book is not None:
                updates["completed_book"] = normalize_completed_flag(completed_book)
            if book_category is not None:
                base_note_for_cat = str(updates.get("note") if "note" in updates else cur_note)
                updates["note"] = update_book_note_tags(
                    base_note_for_cat,
                    book_category=("" if book_category in ("", "auto") else book_category),
                )
                ov_key = rid_req or (str(matched_row.get("系統ID") or "").strip() if matched_row else "") or bk or ot
                if ov_key:
                    touched_book_ov_keys.append(ov_key)
                ser_cand = (
                    str(updates.get("series_name") or "").strip()
                    or str(it.get("series_name") or "").strip()
                    or (get_row_series_name(matched_row)[0] if matched_row else "")
                    or parse_book_title(ot).series_name
                )
                if ser_cand:
                    touched_series_names.append(ser_cand)
            if not updates:
                continue
            final_rid = rid_req or (str(matched_row.get("系統ID") or "").strip() if matched_row else "")
            gas_items.append({
                "sheet_type": sheet_type,
                "record_id": final_rid,
                "book_key": bk,
                "orig_title": ot,
                "orig_isbn": oi,
                "updates": updates,
            })
            if matched_row is not None:
                rev_u: Dict[str, Any] = {}
                for uk, cname in batch_col_map:
                    if uk in updates:
                        rev_u[uk] = matched_row.get(cname, "")
                        matched_row[cname] = updates[uk]
                if rev_u:
                    revert_updates.append({
                        "sheet_type": sheet_type,
                        "record_id": final_rid,
                        "book_key": bk,
                        "orig_title": ot,
                        "orig_isbn": oi,
                        "updates": rev_u,
                    })

        if not gas_items:
            return jsonify({"ok": False, "error": "沒有可更新的欄位"}), 400

        # 同步更新本機與雲端分類偏好（單本覆寫＋可選系列預設分類，讓所有入口與手機端立即一致）
        updated_cfg_ov: Dict[str, Any] = {}
        if book_category is not None:
            cfg_now = load_config()
            b_ov = dict(cfg_now.get("book_category_overrides") or {})
            s_ov = dict(cfg_now.get("series_category_overrides") or {})
            for k in touched_book_ov_keys:
                if book_category in ("", "auto"):
                    b_ov.pop(k, None)
                else:
                    b_ov[k] = book_category
            if apply_series_category:
                for sn in set(touched_series_names):
                    if book_category in ("", "auto"):
                        s_ov.pop(sn, None)
                    else:
                        s_ov[sn] = book_category
            saved_cfg = save_config({
                "book_category_overrides": b_ov,
                "series_category_overrides": s_ov,
            })
            updated_cfg_ov = {
                "book_category_overrides": saved_cfg.get("book_category_overrides") or {},
                "series_category_overrides": saved_cfg.get("series_category_overrides") or {},
            }
            if apply_series_category and get_gas().is_configured():
                sync_engine.enqueue_settings_backup(reason="batch_category_override")

        if _can_use_local_first(state, explicit=bool(data.get("local_first"))):
            _save_sheet_state_with_meta(state)
            if revert_updates:
                sample_names = "、".join(x["orig_title"] for x in revert_updates[:3] if x.get("orig_title"))
                _push_undo_snapshot(
                    op_type="batch_update",
                    label=f"🛠️ 批次修改 {len(revert_updates)} 本書籍屬性",
                    summary=sample_names + ("…" if len(revert_updates) > 3 else ""),
                    revert_updates=revert_updates,
                )
            op = sync_engine.enqueue({
                "op": "batch_patch",
                "sheet_type": sheet_type,
                "items": gas_items,
                "orig_title": f"批次修改 {len(gas_items)} 本",
            })
            logger.success("BOOKS", "sheet.batch_update.local", f"⚡ 本機秒批次更新 {len(gas_items)} 本書籍屬性（排隊同步雲端）")
            return jsonify({
                "ok": True,
                "local_first": True,
                "op_id": op["op_id"],
                "result": {"updated": len(gas_items)},
                "updated": len(gas_items),
                "sync_status": sync_engine.get_status(),
                **updated_cfg_ov,
            })

        try:
            res = get_gas().batch_update_books(gas_items)
            if isinstance(res, dict) and res.get("revision"):
                state["revision"] = res["revision"]
            _save_sheet_state_with_meta(state)
            if revert_updates:
                sample_names = "、".join(x["orig_title"] for x in revert_updates[:3] if x.get("orig_title"))
                _push_undo_snapshot(
                    op_type="batch_update",
                    label=f"🛠️ 批次修改 {len(revert_updates)} 本書籍屬性",
                    summary=sample_names + ("…" if len(revert_updates) > 3 else ""),
                    revert_updates=revert_updates,
                )
            _schedule_bg_sheet_refresh()
            logger.success("BOOKS", "sheet.batch_update", f"批次更新完成：{res.get('updated', len(gas_items))} 本書籍")
            return jsonify({"ok": True, "result": res, "updated": res.get("updated", len(gas_items)), **updated_cfg_ov})
        except GasClientError as exc:
            reconcile = _reconcile_after_write_error(get_gas(), pre_rev, f"批次更新 {len(gas_items)} 本書籍")
            logger.error("BOOKS", "sheet.batch_update_fail", f"批次更新失敗：{exc}", reconcile.get("message", ""))
            return jsonify({"ok": False, "error": str(exc), "reconcile": reconcile}), 400

    @app.route("/api/sheet/batch_move_wishlist", methods=["POST"])
    def api_sheet_batch_move_wishlist():
        """v3.0.0：單次請求批次將多筆待購書籍於「實體待購買清單」⇄「電子書待購買清單」間互轉。"""
        data = request.get_json(force=True) or {}
        from_sheet = str(data.get("from_sheet") or "").strip().lower()
        to_sheet = str(data.get("to_sheet") or "").strip().lower()
        items = data.get("items") or []
        remember_series = bool(data.get("remember_series", False))
        if from_sheet not in ("physical", "ebook") or to_sheet not in ("physical", "ebook") or from_sheet == to_sheet:
            return jsonify({"ok": False, "error": "來源與目標待購分頁參數無效"}), 400
        if not items or not isinstance(items, list):
            return jsonify({"ok": False, "error": "請先勾選至少一本待購書籍"}), 400
        state = storage.get_kv("sheet_state") or {}
        pre_rev = int(state.get("revision") or 0)
        if _can_use_local_first(state, explicit=bool(data.get("local_first"))):
            src_field = "wishlist" if from_sheet == "physical" else "ebook_wishlist"
            dst_field = "wishlist" if to_sheet == "physical" else "ebook_wishlist"
            target_keys = {str(x.get("book_key") or "").strip() for x in items if x.get("book_key")}
            target_titles = {str(x.get("title") or "").strip() for x in items if x.get("title")}
            kept = []
            moved_cnt = 0
            for r in (state.get(src_field) or []):
                rk = str(r.get("辨識鍵") or r.get("書名") or "").strip()
                rt = str(r.get("書名") or "").strip()
                if (rk and rk in target_keys) or (rt and rt in target_titles):
                    mv = dict(r)
                    mv["載體類型"] = "電子書" if to_sheet == "ebook" else "實體書"
                    state.setdefault(dst_field, []).append(mv)
                    moved_cnt += 1
                else:
                    kept.append(r)
            state[src_field] = kept
            _save_sheet_state_with_meta(state)
            sample_t = "、".join(str(x.get("title") or "") for x in items[:3] if x.get("title"))
            _push_undo_snapshot(
                op_type="move",
                label=f"⇄ 批次互轉 {len(items)} 本待購書籍",
                summary=sample_t + ("…" if len(items) > 3 else ""),
                revert_moves=[{"from_sheet": to_sheet, "to_sheet": from_sheet, "items": list(items)}],
            )
            op = sync_engine.enqueue({
                "op": "move",
                "sheet_type": from_sheet,
                "from_sheet": from_sheet,
                "to_sheet": to_sheet,
                "items": list(items),
                "orig_title": sample_t,
            })
            saved_overrides = None
            if remember_series:
                cfg_now = load_config()
                ov_map = dict(cfg_now.get("series_target_overrides") or {})
                for x in items:
                    sn = parse_book_title(str(x.get("title") or "")).series_name
                    if sn:
                        ov_map[sn] = to_sheet
                saved_overrides = save_config({"series_target_overrides": ov_map}).get("series_target_overrides")
            dest_label = "電子書待購買清單" if to_sheet == "ebook" else "待購買清單"
            logger.success("BOOKS", "sheet.batch_move_wishlist.local", f"⚡ 本機秒批次搬移 {moved_cnt or len(items)} 本至「{dest_label}」（排隊同步雲端）")
            out_p = {
                "ok": True,
                "local_first": True,
                "op_id": op["op_id"],
                "result": {"moved": moved_cnt or len(items), "destination": dest_label},
                "moved": moved_cnt or len(items),
                "destination": dest_label,
                "sync_status": sync_engine.get_status(),
            }
            if saved_overrides is not None:
                out_p["series_target_overrides"] = saved_overrides
            return jsonify(out_p)

        try:
            res = get_gas().batch_move_wishlist(from_sheet, to_sheet, items)
            src_field = "wishlist" if from_sheet == "physical" else "ebook_wishlist"
            dst_field = "wishlist" if to_sheet == "physical" else "ebook_wishlist"
            target_keys = {str(x.get("book_key") or "").strip() for x in items if x.get("book_key")}
            target_titles = {str(x.get("title") or "").strip() for x in items if x.get("title")}
            kept = []
            for r in (state.get(src_field) or []):
                rk = str(r.get("辨識鍵") or r.get("書名") or "").strip()
                rt = str(r.get("書名") or "").strip()
                if (rk and rk in target_keys) or (rt and rt in target_titles):
                    state.setdefault(dst_field, []).append(dict(r))
                else:
                    kept.append(r)
            state[src_field] = kept
            if isinstance(res, dict) and res.get("revision"):
                state["revision"] = res["revision"]
            _save_sheet_state_with_meta(state)
            sample_t = "、".join(str(x.get("title") or "") for x in items[:3] if x.get("title"))
            _push_undo_snapshot(
                op_type="move",
                label=f"⇄ 批次互轉 {len(items)} 本待購書籍",
                summary=sample_t + ("…" if len(items) > 3 else ""),
                revert_moves=[{"from_sheet": to_sheet, "to_sheet": from_sheet, "items": list(items)}],
            )
            saved_overrides = None
            if remember_series:
                cfg_now = load_config()
                ov_map = dict(cfg_now.get("series_target_overrides") or {})
                for x in items:
                    sn = parse_book_title(str(x.get("title") or "")).series_name
                    if sn:
                        ov_map[sn] = to_sheet
                saved_overrides = save_config({"series_target_overrides": ov_map}).get("series_target_overrides")
            _schedule_bg_sheet_refresh()
            dest_label = res.get("destination") or ("電子書待購買清單" if to_sheet == "ebook" else "待購買清單")
            logger.success("BOOKS", "sheet.batch_move_wishlist", f"已批次搬移 {res.get('moved', len(items))} 本至「{dest_label}」")
            out_p = {"ok": True, "result": res, "moved": res.get("moved", len(items)), "destination": dest_label}
            if saved_overrides is not None:
                out_p["series_target_overrides"] = saved_overrides
            return jsonify(out_p)
        except GasClientError as exc:
            reconcile = _reconcile_after_write_error(get_gas(), pre_rev, f"批次搬移 {len(items)} 本待購書籍")
            logger.error("BOOKS", "sheet.batch_move_fail", f"批次搬移失敗：{exc}", reconcile.get("message", ""))
            return jsonify({"ok": False, "error": str(exc), "reconcile": reconcile}), 400

    @app.route("/api/sheet/init", methods=["POST"])
    def api_sheet_init():
        ok_f, err_f = _ensure_outbox_flushed_for_heavy_op("初始化標準分頁")
        if not ok_f:
            return jsonify({"ok": False, "pending_flush_failed": True, "error": err_f}), 409
        try:
            res = get_gas().init_sheets()
            logger.success("BOOKS", "books.sheet.init", "初始化標準 28 欄與全部功能分頁完成", json.dumps(res, ensure_ascii=False))
            return jsonify({"ok": True, "result": res})
        except GasClientError as exc:
            logger.error("BOOKS", "books.sheet.init_error", f"初始化標準分頁失敗：{exc}")
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/sheet/sort", methods=["POST"])
    def api_sheet_sort():
        ok_f, err_f = _ensure_outbox_flushed_for_heavy_op("重排書單分頁")
        if not ok_f:
            return jsonify({"ok": False, "pending_flush_failed": True, "error": err_f}), 409
        try:
            res = get_gas().sort_sheets()
            logger.success("BOOKS", "books.sheet.sort", "已完成所有書單分頁依集數由小至大排序")
            return jsonify({"ok": True, "result": res})
        except GasClientError as exc:
            logger.error("BOOKS", "books.sheet.sort_error", f"表單重新排序失敗：{exc}")
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/sheet/refresh_fix", methods=["POST"])
    def api_sheet_refresh_fix():
        """
        一鍵刷新並修正現有表單（對齊 28 欄標準表頭・統一出版社・依規則分流・安全保留所有既有欄位）。
        """
        logger.info("BOOKS", "books.sheet.refresh_fix_start", "開始一鍵刷新並修正試算表（28 欄對齊・統一出版社・依規則分流）")
        ok_f, err_f = _ensure_outbox_flushed_for_heavy_op("一鍵刷新修正表單")
        if not ok_f:
            return jsonify({"ok": False, "pending_flush_failed": True, "error": err_f}), 409
        _backup_sheet_state_json("refresh_fix")
        try:
            cfg = load_config()
            phys_pubs, ebook_pubs, def_target = _routing_cfg(cfg)
            gas = get_gas()
            res = gas.refresh_and_fix_sheets(
                physical_publishers=phys_pubs,
                ebook_publishers=ebook_pubs,
                default_target_sheet=def_target,
                series_target_overrides=cfg.get("series_target_overrides") or {},
            )

            state = gas.get_state()
            _save_sheet_state_with_meta(state)
            logger.success(
                "BOOKS",
                "books.sheet.refresh_fix_done",
                f"刷新修正表單完成：實體待購 {res.get('physical_count', 0)} 本、電子書待購 {res.get('ebook_count', 0)} 本",
            )
            return jsonify({"ok": True, "result": res})
        except GasClientError as exc:
            logger.error("BOOKS", "books.sheet.refresh_fix_error", f"刷新修正表單失敗：{exc}")
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/sheet/enrich_all", methods=["POST"])
    def api_sheet_enrich_all():
        """
        v5.0.3 統一全表單缺漏資訊補齊中心（100% 經由 JobManager + CloudWriteGateway）：
        - 統一走 `core/job_manager.py` 調度，前端經標準 `GET /api/jobs/<job_id>` 與 `POST /api/jobs/<job_id>/stop` 控制。
        - 預設略過同人誌（`skip_doujin=True`），不送台灣書店白查。
        - 嚴格走 `CloudWriteGateway`（標準 `"op": "batch_patch"`）僅回寫實際補齊之標準欄位，
          100% 保留 28 欄全部既有資料（封面、標籤、AB 作品群組、書櫃位置、社團等）並自動留存 `undo_snapshots` 還原點。
        - 完整輸出逐筆失敗與略過明細至 LOG 中心，完成後自動失效 MemoryIndex 並連動更新創作人樞紐。
        """
        data = request.get_json(silent=True) or {}
        raw_sheets = data.get("sheets") if "sheets" in data else ["physical", "ebook", "purchased"]
        valid_sheets = [s for s in (raw_sheets or []) if s in ("physical", "ebook", "purchased")]
        if not valid_sheets:
            return jsonify({"ok": False, "error": "請至少勾選一個要補齊的分頁"}), 400

        mode = str(data.get("mode") or "all").strip().lower()
        if mode not in ("all", "isbn", "publisher", "illustrator"):
            return jsonify({"ok": False, "error": f"不支援的補齊模式：{mode}"}), 400
        max_books = int(data.get("max_books") or 0)
        skip_doujin = bool(data.get("skip_doujin", True))

        gas = get_gas()
        if gas.is_configured():
            ok_f, err_f = _ensure_outbox_flushed_for_heavy_op("全表單統一補齊")
            if not ok_f:
                return jsonify({"ok": False, "pending_flush_failed": True, "error": err_f}), 409

        def _row_to_book(r: Dict[str, Any], phys_pubs: List[str]) -> BookItem:
            return BookItem.from_raw(
                {
                    "title": str(r.get("書名") or "").strip(),
                    "author": r.get("作者", ""),
                    "illustrator": r.get("繪師", ""),
                    "publisher": r.get("出版社", ""),
                    "publish_date": r.get("出版日", ""),
                    "list_price": r.get("定價", ""),
                    "sale_price": r.get("優惠價", ""),
                    "store": r.get("書店來源", ""),
                    "url": r.get("連結", ""),
                    "added_date": r.get("加入日期", ""),
                    "note": r.get("備註", ""),
                    "isbn": r.get("ISBN", ""),
                },
                physical_publishers=phys_pubs,
            )

        def _needs_enrich(b: BookItem) -> bool:
            if mode == "isbn":
                return not bool(b.isbn)
            if mode == "publisher":
                return not bool(b.publisher)
            if mode == "illustrator":
                return not bool(b.illustrator)
            return not (b.publisher and b.author and b.publish_date and b.url and b.sale_price and b.isbn)

        def _worker(handle) -> Dict[str, Any]:
            t_job = time.monotonic()
            handle.update(
                done=0,
                total=0,
                message="正在讀取最新書單並進行同系列推斷...",
                meta={
                    "current_sheet": "初始化中",
                    "current_title": "正在讀取書單並進行同系列推斷...",
                    "inferred_publishers": 0,
                    "enriched": 0,
                    "failed": 0,
                    "skipped_doujin": 0,
                    "summary": "",
                },
            )
            cfg = load_config()
            phys_pubs, _, _ = _routing_cfg(cfg)
            scrapers = load_external_scrapers(cfg.get("enabled_scrapers"))
            require_isbn = mode in ("all", "isbn")
            require_illustrator = (mode == "illustrator")

            if gas.is_configured():
                state = gas.get_state()
                legacy = storage.get_kv("legacy_data") or gas.get_legacy_data()
                storage.set_kv("legacy_data", legacy)
            else:
                state = dict(storage.get_kv("sheet_state") or {})
                legacy = storage.get_kv("legacy_data") or {}

            sheet_specs = (
                ("physical", "wishlist", "待購買清單（實體）"),
                ("ebook", "ebook_wishlist", "電子書待購買清單"),
                ("purchased", "purchased", "已購買清單(新)"),
            )
            all_entries: List[Dict[str, Any]] = []
            all_book_objs: List[BookItem] = []
            skipped_doujin_titles: List[str] = []

            for st_code, state_key, st_label in sheet_specs:
                for r in (state.get(state_key) or []):
                    if not isinstance(r, dict):
                        continue
                    title = str(r.get("書名") or "").strip()
                    if not title:
                        continue
                    it = _row_to_book(r, phys_pubs)
                    if it.publisher and "bookwalker" in it.publisher.lower().replace("☆", ""):
                        it.publisher = ""
                    all_book_objs.append(it)
                    if st_code not in valid_sheets:
                        continue
                    if skip_doujin and is_row_doujin_book(r):
                        skipped_doujin_titles.append(title)
                        continue
                    all_entries.append({
                        "sheet_type": st_code,
                        "sheet_label": st_label,
                        "row": r,
                        "book": it,
                        "orig_snapshot": {
                            "author": str(r.get("作者") or "").strip(),
                            "illustrator": str(r.get("繪師") or "").strip(),
                            "publisher": str(r.get("出版社") or "").strip(),
                            "publish_date": str(r.get("出版日") or "").strip(),
                            "list_price": r.get("定價", ""),
                            "sale_price": r.get("優惠價", ""),
                            "store": str(r.get("書店來源") or "").strip(),
                            "url": str(r.get("連結") or "").strip(),
                            "isbn": normalize_isbn(str(r.get("ISBN") or "")),
                        },
                    })

            # 階段 A：1 秒免上網同系列出版社／繪師推斷
            series_pub_map = build_series_publisher_map(state, legacy, extra_books=all_book_objs)
            selected_books = [e["book"] for e in all_entries]
            inferred = apply_series_publisher_inference(selected_books, series_pub_map, physical_publishers=phys_pubs)

            series_ill_map: Dict[str, str] = {}
            for b_obj in all_book_objs:
                if b_obj.series_key and b_obj.illustrator and b_obj.series_key not in series_ill_map:
                    series_ill_map[b_obj.series_key] = b_obj.illustrator
            if series_ill_map:
                for b_obj in selected_books:
                    if b_obj.series_key and not b_obj.illustrator and b_obj.series_key in series_ill_map:
                        b_obj.illustrator = series_ill_map[b_obj.series_key]
                        inferred += 1

            # 階段 B：建立待連網補齊佇列
            queue = [e for e in all_entries if _needs_enrich(e["book"])]
            if max_books > 0:
                queue = queue[:max_books]

            handle.update(
                done=0,
                total=len(queue),
                message=f"同系列推斷 {inferred} 筆，準備上網補齊 {len(queue)} 本...",
                meta={
                    "inferred_publishers": inferred,
                    "skipped_doujin": len(skipped_doujin_titles),
                },
            )

            enriched_count = 0
            failed_details: List[str] = []
            for idx, entry in enumerate(queue, start=1):
                if handle.should_stop():
                    break
                book = entry["book"]
                sheet_label = entry["sheet_label"]
                handle.update(
                    done=idx - 1,
                    total=len(queue),
                    message=f"[{sheet_label}] 查詢：{book.title}",
                    meta={
                        "current_sheet": sheet_label,
                        "current_title": book.title,
                        "enriched": enriched_count,
                        "failed": len(failed_details),
                        "inferred_publishers": inferred,
                    },
                )
                if mode == "publisher" and not book.publisher and book.series_key in series_pub_map:
                    book.publisher = series_pub_map[book.series_key]
                    book.target_sheet = classify_purchase_target(book.publisher, phys_pubs)
                    enriched_count += 1
                else:
                    t0 = time.monotonic()
                    _, updated = enrich_single_book(
                        book,
                        scrapers,
                        storage,
                        use_cache=True,
                        physical_publishers=phys_pubs,
                        require_isbn=require_isbn,
                        require_illustrator=require_illustrator,
                        weights=cfg.get("enrich_weights"),
                        config=cfg,
                    )
                    elapsed = time.monotonic() - t0
                    if updated:
                        enriched_count += 1
                        if book.publisher and book.series_key:
                            series_pub_map.setdefault(book.series_key, book.publisher)
                        if book.illustrator and book.series_key:
                            series_ill_map.setdefault(book.series_key, book.illustrator)
                    else:
                        failed_details.append(
                            f"・《{book.title}》｜{sheet_label}｜模式：{mode}｜原因：各大書店查無可補齊之新欄位"
                        )
                    if elapsed > 0.05:
                        time.sleep(0.15)

                handle.update(
                    done=idx,
                    total=len(queue),
                    meta={
                        "current_sheet": sheet_label,
                        "current_title": book.title,
                        "enriched": enriched_count,
                        "failed": len(failed_details),
                        "inferred_publishers": inferred,
                    },
                )

            # 階段 C：結束前再執行一次同系列推斷，嘉惠同系列其餘集數
            inferred2 = apply_series_publisher_inference(selected_books, series_pub_map, physical_publishers=phys_pubs)
            total_inferred = inferred + inferred2

            # 階段 D：精準比對欄位差異 → 僅回寫補到的標準欄位（100% 保留 28 欄全部既有資料！）
            patch_items: List[Dict[str, Any]] = []
            revert_updates: List[Dict[str, Any]] = []
            touched_creators = False
            field_pairs = (
                ("author", "作者"),
                ("illustrator", "繪師"),
                ("publisher", "出版社"),
                ("publish_date", "出版日"),
                ("list_price", "定價"),
                ("sale_price", "優惠價"),
                ("store", "書店來源"),
                ("url", "連結"),
                ("isbn", "ISBN"),
            )

            for entry in all_entries:
                r = entry["row"]
                b = entry["book"]
                orig = entry["orig_snapshot"]
                new_vals = {
                    "author": str(b.author or "").strip(),
                    "illustrator": str(b.illustrator or "").strip(),
                    "publisher": str(b.publisher or "").strip(),
                    "publish_date": str(b.publish_date or "").strip(),
                    "list_price": b.list_price if b.list_price not in (None, "") else "",
                    "sale_price": b.sale_price if b.sale_price not in (None, "") else "",
                    "store": str(b.store or "").strip(),
                    "url": str(b.url or "").strip(),
                    "isbn": normalize_isbn(str(b.isbn or "")),
                }
                updates: Dict[str, Any] = {}
                rev_u: Dict[str, Any] = {}
                for eng_k, zh_k in field_pairs:
                    nv = new_vals[eng_k]
                    ov = orig[eng_k]
                    # 只補齊原本空白或書名來源為空的值（絕不蓋掉使用者既有填寫與非目標欄位）
                    if nv not in ("", None) and (ov in ("", None) or (eng_k == "publisher" and "bookwalker" in str(ov).lower().replace("☆", ""))):
                        updates[eng_k] = nv
                        rev_u[eng_k] = ov
                        r[zh_k] = nv
                        if eng_k in ("author", "illustrator"):
                            touched_creators = True
                if updates:
                    rid = str(r.get("系統ID") or "").strip()
                    bk = str(r.get("辨識鍵") or r.get("書名") or "").strip()
                    ot = str(r.get("書名") or "").strip()
                    oi = orig["isbn"]
                    patch_items.append({
                        "sheet_type": entry["sheet_type"],
                        "record_id": rid,
                        "book_key": bk,
                        "orig_title": ot,
                        "orig_isbn": oi,
                        "updates": updates,
                    })
                    revert_updates.append({
                        "sheet_type": entry["sheet_type"],
                        "record_id": rid,
                        "book_key": bk,
                        "orig_title": ot,
                        "orig_isbn": oi,
                        "updates": rev_u,
                    })

            flush_res: Dict[str, Any] = {}
            if patch_items:
                handle.update(
                    message=f"正在經由雲端寫入閘道更新 {len(patch_items)} 本補齊書籍...",
                    meta={"current_sheet": "寫回試算表", "current_title": f"正在安全寫回 {len(patch_items)} 本書籍..."},
                )
                _save_sheet_state_with_meta(state)
                sample_t = "、".join(x["orig_title"] for x in patch_items[:3])
                _push_undo_snapshot(
                    op_type="batch_update",
                    label=f"✨ 統一補齊中心批次補齊（{len(patch_items)} 本）",
                    summary=sample_t + ("…" if len(patch_items) > 3 else ""),
                    revert_updates=revert_updates,
                )
                sync_engine.enqueue({
                    "op": "batch_patch",
                    "sheet_type": "mixed",
                    "items": patch_items,
                    "orig_title": f"統一補齊 {len(patch_items)} 本",
                })
                if gas.is_configured():
                    try:
                        flush_res = sync_engine.flush_once() or {}
                    except Exception:
                        flush_res = {}
                if touched_creators:
                    try:
                        from core.db.repositories.collection_repo import CollectionRepository as _CRepoEnr
                        _CRepoEnr().auto_sync_persons_from_library(state, cfg.get("doujin_circles") or [])
                        _schedule_collection_cloud_sync("enrich_all")
                    except Exception:
                        pass

            summary_str = (
                f"實際回寫 {len(patch_items)} 本（同系列推斷 {total_inferred} 筆・連網補齊 {enriched_count} 筆・"
                f"查無新資料 {len(failed_details)} 筆・略過同人本 {len(skipped_doujin_titles)} 本）"
            )
            handle.update(
                done=len(queue) if not handle.should_stop() else handle.done,
                total=len(queue),
                message=summary_str,
                meta={
                    "current_sheet": "完成",
                    "current_title": "已透過雲端寫入閘道安全寫回！",
                    "inferred_publishers": total_inferred,
                    "enriched": enriched_count,
                    "updated_rows": len(patch_items),
                    "failed": len(failed_details),
                    "skipped_doujin": len(skipped_doujin_titles),
                    "summary": summary_str,
                },
            )
            detail_parts: List[str] = []
            if failed_details:
                detail_parts.append(
                    f"【查無新欄位明細（{len(failed_details)} 筆）】\n" + "\n".join(failed_details[:100])
                    + (f"\n...等共 {len(failed_details)} 筆" if len(failed_details) > 100 else "")
                )
            if skipped_doujin_titles:
                detail_parts.append(
                    f"【自動略過同人誌（共 {len(skipped_doujin_titles)} 本）】\n"
                    + "、".join(skipped_doujin_titles[:25]) + ("…" if len(skipped_doujin_titles) > 25 else "")
                )
            log_msg = f"✨ 統一補齊完成（{time.monotonic() - t_job:.1f}s）：{summary_str}"
            if failed_details:
                logger.warn("BOOKS", "books.enrich_all.done", log_msg, details="\n\n".join(detail_parts))
            else:
                logger.success("BOOKS", "books.enrich_all.done", log_msg, details="\n\n".join(detail_parts))
            return {
                "updated_rows": len(patch_items),
                "enriched": enriched_count,
                "inferred_publishers": total_inferred,
                "failed_count": len(failed_details),
                "skipped_doujin": len(skipped_doujin_titles),
                "summary": summary_str,
                "flush": flush_res,
            }

        sub = job_manager.submit(
            kind="sheet_enrich_all",
            label=f"全表單統一補齊（{','.join(valid_sheets)}｜{mode}）",
            fn=_worker,
            lock_key="sheet_enrich_all",
            module="BOOKS",
        )
        job_info = sub.get("job") or {}
        return jsonify({
            "ok": True,
            "job_id": job_info.get("job_id", ""),
            "job": job_info,
            "busy": bool(sub.get("busy")),
        })

    @app.route("/api/sheet/transfer", methods=["POST"])
    def api_sheet_transfer():
        """將勾選已購買的書籍轉移至「已購買清單(新)」（支援實體／電子書單獨或同時轉移；v4.3.3 電腦端本地優先）。"""
        data = request.get_json(silent=True) or {}
        book_keys = data.get("book_keys") or []
        source_sheet = str(data.get("source_sheet") or "both")
        state = storage.get_kv("sheet_state") or {}
        if book_keys and _can_use_local_first(state, explicit=bool(data.get("local_first"))):
            key_set = {str(k).strip() for k in book_keys if str(k).strip()}
            today_s = datetime.now().strftime("%Y-%m-%d")
            moved_books: List[Dict[str, Any]] = []
            for lf, src_tag in (("wishlist", "physical"), ("ebook_wishlist", "ebook")):
                if source_sheet not in ("both", src_tag):
                    continue
                kept = []
                for x in (state.get(lf) or []):
                    xk = str(x.get("辨識鍵") or x.get("書名") or "").strip()
                    if xk in key_set:
                        moved_books.append({
                            "title": x.get("書名", ""),
                            "volume_label": x.get("集數", ""),
                            "edition": x.get("版本", "普通版"),
                            "author": x.get("作者", ""),
                            "publisher": x.get("出版社", ""),
                            "publish_date": x.get("出版日", ""),
                            "list_price": x.get("定價", ""),
                            "sale_price": x.get("優惠價", ""),
                            "store": x.get("書店來源", ""),
                            "url": x.get("連結", ""),
                            "added_date": x.get("加入日期", today_s),
                            "note": x.get("備註", ""),
                            "media_type": x.get("載體類型") or ("電子書" if src_tag == "ebook" else "實體書"),
                            "circle": x.get("社團", ""),
                            "isbn": x.get("ISBN", ""),
                            "book_key": xk,
                            "record_id": str(x.get("系統ID") or ""),
                            "purchased_date": today_s,
                        })
                    else:
                        kept.append(x)
                state[lf] = kept
            if moved_books:
                _local_merge_purchased_rows(state, moved_books, today_s)
                _save_sheet_state_with_meta(state)
                op = sync_engine.enqueue({
                    "op": "transfer",
                    "sheet_type": source_sheet,
                    "source_sheet": source_sheet,
                    "book_keys": list(key_set),
                    "orig_title": moved_books[0].get("title", ""),
                })
                logger.success("BOOKS", "sheet.transfer.local", f"⚡ 本機秒轉移 {len(moved_books)} 本已購書籍至「已購買清單(新)」（排隊同步雲端）")
                return jsonify({
                    "ok": True,
                    "local_first": True,
                    "op_id": op["op_id"],
                    "result": {"transferred": len(moved_books)},
                    "sync_status": sync_engine.get_status(),
                })
        try:
            gas = get_gas()
            res = gas.transfer_purchased(book_keys, source_sheet=source_sheet)
            state = gas.get_state()
            storage.set_kv("sheet_state", state)
            logger.success("BOOKS", "sheet.transfer.done", f"已將 {res.get('transferred', 0)} 本已購書籍轉移至「已購買清單(新)」（來源：{source_sheet}）")
            return jsonify({"ok": True, "result": res})
        except GasClientError as exc:
            logger.error("BOOKS", "sheet.transfer.error", f"轉移已購買書籍失敗：{exc}")
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/sheet/sync_tracked", methods=["POST"])
    def api_sheet_sync_tracked():
        """彙整待購買清單、已購買清單(新)、舊已購買（與選配舊分頁）同步至「追蹤系列」分頁。"""
        try:
            cfg = load_config()
            gas = get_gas()
            state = gas.get_state()
            legacy = gas.get_legacy_data()
            extra_roles = cfg.get("extra_sheet_roles") or {}
            need_extra = [k for k, v in extra_roles.items() if v in ("tracking_only", "wishlist", "purchased")]
            if need_extra:
                try:
                    ex_res = gas.read_extra_sheets(need_extra)
                    if isinstance(ex_res, dict) and isinstance(ex_res.get("extra_sheets"), dict):
                        legacy["extra_sheets"] = ex_res["extra_sheets"]
                except Exception:
                    pass
            storage.set_kv("legacy_data", legacy)
            index = _build_index_for_cfg(cfg, state, legacy)
            today_str = datetime.now().strftime("%Y-%m-%d")
            state["tracked"] = [
                {
                    "啟用追蹤": bool(t.get("enabled", True)),
                    "系列名": t.get("series_name") or "",
                    "目前最高集數": t.get("max_volume_label") or "",
                    "追蹤來源": t.get("sources") or "",
                    "待買冊數": int(t.get("wishlist_count") or 0),
                    "已買冊數": int(t.get("bought_count") or 0),
                    "最新更新日": today_str,
                    "備註": t.get("note") or "",
                    "已合併舊名稱": t.get("merged_aliases_str") or "",
                }
                for t in (index.get("tracked_list") or [])
            ]
            storage.set_kv("sheet_state", state)
            res = gas.sync_tracked_series(index["tracked_list"])
            logger.success("BOOKS", "tracked.sync.done", f"已重新彙整並同步 {len(index['tracked_list'])} 個追蹤系列至試算表")
            return jsonify({"ok": True, "result": res, "tracked_list": index["tracked_list"]})
        except GasClientError as exc:
            logger.error("BOOKS", "tracked.sync.error", f"同步追蹤系列失敗：{exc}")
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/sheet/tracked/update", methods=["POST"])
    def api_sheet_tracked_update():
        """更新追蹤系列的啟用／停追狀態並同步到試算表（v5.0.12：支援 Local-First 毫秒存檔 ＋ CloudWriteGateway P3 摺疊推送）。"""
        data = request.get_json(force=True) or {}
        series_list = data.get("series_list") or []
        state = storage.get_kv("sheet_state") or {}
        today_str_tu = datetime.now().strftime("%Y-%m-%d")
        if isinstance(series_list, list) and series_list:
            state["tracked"] = [
                {
                    "啟用追蹤": bool(t.get("enabled", True)),
                    "系列名": t.get("series_name") or "",
                    "目前最高集數": t.get("max_volume_label") or "",
                    "追蹤來源": t.get("sources") or "",
                    "待買冊數": int(t.get("wishlist_count") or 0),
                    "已買冊數": int(t.get("bought_count") or 0),
                    "最新更新日": today_str_tu,
                    "備註": t.get("note") or "",
                    "已合併舊名稱": t.get("merged_aliases_str") or "",
                    "作品群組": t.get("work_group") or "",
                }
                for t in series_list
                if isinstance(t, dict)
            ]
        if _can_use_local_first(state, explicit=bool(data.get("local_first"))):
            _save_sheet_state_with_meta(state)
            if get_gas().is_configured():
                sync_engine.enqueue_tracked_series(series_list, reason="tracked_toggle", delay_sec=4.0)
            logger.success("BOOKS", "tracked.update.local", f"⚡ 本機即時儲存 {len(series_list)} 筆追蹤系列開關變更（排隊同步雲端）")
            return jsonify({
                "ok": True,
                "local_first": True,
                "result": {"total_series": len(series_list)},
                "sync_status": sync_engine.get_status(),
            })
        try:
            res = get_gas().sync_tracked_series(series_list)
            _save_sheet_state_with_meta(state)
            logger.success("BOOKS", "tracked.update.done", f"已儲存 {len(series_list)} 筆追蹤系列開關變更至試算表")
            return jsonify({"ok": True, "result": res})
        except GasClientError as exc:
            logger.error("BOOKS", "tracked.update.error", f"儲存追蹤系列開關失敗：{exc}")
            return jsonify({"ok": False, "error": str(exc)}), 400

    # （v5.0.3：已移除舊「未購買」一次性轉檔端點與被遮蔽的舊 /api/jobs/* 路由；所有背景長任務統一由 core/job_manager.py 與 routes/jobs.py 管理）

    # ==================== 系統設定、自動排程（A/B/C）、動作 LOG & GAS 程式碼 ====================
    @app.route("/api/config", methods=["GET"])
    def api_get_config():
        return jsonify({
            "ok": True,
            "app_version": APP_VERSION,
            "required_gas_version": REQUIRED_GAS_VERSION,
            "config": load_config(),
            "genre_catalog": GENRE_CATALOG,
        })

    @app.route("/api/config/export", methods=["GET"])
    def api_config_export():
        """v3.0.0：匯出不含密鑰的個人規則快照（或加 ?full=1 匯出完整移機備份）。"""
        cfg = load_config()
        full = request.args.get("full") == "1"
        payload = cfg if full else export_portable_rules(cfg)
        fname = "booktracker_config_full.json" if full else "booktracker_rules_backup.json"
        return Response(
            json.dumps(payload, ensure_ascii=False, indent=2),
            mimetype="application/json",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )

    @app.route("/api/config/import", methods=["POST"])
    def api_config_import():
        """v3.0.0：匯入本機備份的設定／規則 JSON 並寫入主程式 config.json。"""
        data = request.get_json(force=True) or {}
        if not isinstance(data, dict) or not data:
            return jsonify({"ok": False, "error": "匯入內容不是有效的 JSON 設定物件"}), 400
        clean = {k: v for k, v in data.items() if k != "schema"}
        saved = save_config(clean)
        logger.success("SYSTEM", "config.import", f"已匯入設定檔（共 {len(clean)} 項欄位）")
        return jsonify({"ok": True, "config": saved, "imported_keys": len(clean)})

    @app.route("/api/config/cloud_backup", methods=["POST"])
    def api_config_cloud_backup():
        """v3.0.0：將不含密鑰的個人規則快照安全備份至 Google 試算表隱藏分頁。"""
        try:
            snap = export_portable_rules(load_config())
            res = get_gas().save_settings_backup(snap)
            logger.success("SYSTEM", "config.cloud_backup", f"已將個人規則備份至試算表隱藏分頁（{res.get('updated_at', '')}）")
            return jsonify({"ok": True, "result": res})
        except GasClientError as exc:
            logger.error("SYSTEM", "config.cloud_backup_fail", f"雲端備份規則失敗：{exc}")
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/config/cloud_restore", methods=["POST"])
    def api_config_cloud_restore():
        """v3.0.0：從 Google 試算表隱藏分頁還原個人規則快照（保留本機密鑰不動）。"""
        try:
            res = get_gas().load_settings_backup()
            if not res.get("found") or not isinstance(res.get("snapshot"), dict):
                return jsonify({"ok": False, "error": "試算表內尚未找到規則備份紀錄，請先按「雲端備份規則」"}), 404
            snap = {k: v for k, v in res["snapshot"].items() if k != "schema"}
            saved = save_config(snap)
            logger.success("SYSTEM", "config.cloud_restore", f"已從試算表還原個人規則（備份時間：{res.get('updated_at', '')}）")
            return jsonify({"ok": True, "config": saved, "updated_at": res.get("updated_at", ""), "version": res.get("version", "")})
        except GasClientError as exc:
            logger.error("SYSTEM", "config.cloud_restore_fail", f"雲端還原規則失敗：{exc}")
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/config", methods=["POST"])
    def api_save_config():
        data = request.get_json(force=True) or {}
        saved = save_config(data)
        max_e = (saved.get("logging") or {}).get("max_entries", 1000)
        applied_max = logger.set_max_entries(max_e)
        if applied_max != max_e:
            saved.setdefault("logging", {})["max_entries"] = applied_max
            save_config({"logging": {"max_entries": applied_max}})
        changed_keys = [k for k in data.keys() if k not in ("discord_bot_token", "gas_token", "google_books_api_key", "google_cse_api_key", "google_cse_cx")]
        if any(k in data for k in ("discord_bot_token", "gas_token", "google_books_api_key", "google_cse_api_key", "google_cse_cx")):
            changed_keys.append("金鑰欄位(已遮罩)")
        logger.success("SYSTEM", "config.save", f"已儲存系統設定（更新項目：{', '.join(changed_keys) or '全部'}）")
        return jsonify({"ok": True, "config": saved})

    @app.route("/api/config/test_gas", methods=["POST"])
    def api_test_gas():
        data = request.get_json(silent=True) or {}
        cfg = load_config()
        url = data.get("gas_url") if "gas_url" in data else cfg.get("gas_url", "")
        token = data.get("gas_token") if "gas_token" in data else cfg.get("gas_token", "")
        try:
            res = GasClient(url, token).ping()
            ping_ver = str((res or {}).get("version") or "").strip()
            if ping_ver:
                sync_engine.set_cloud_gas_version(ping_ver, auto_flush_if_pending=True)
            logger.success("BOOKS", "gas.ping.ok", f"Google 試算表連線成功：{res.get('spreadsheet_name', '')}（GAS v{res.get('version', '?')}）")
            return jsonify({"ok": True, "info": res, "sync_status": sync_engine.get_status()})
        except GasClientError as exc:
            logger.error("BOOKS", "gas.ping.fail", f"Google 試算表連線失敗：{exc}")
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/scheduler/status", methods=["GET"])
    def api_scheduler_status():
        cfg = load_config()
        ar = cfg.get("auto_refresh") or {}
        task_name = ar.get("win_task_name") or "BookTracker每日抓書"
        force_ref = request.args.get("force") == "1"
        return jsonify({
            "ok": True,
            "scheduler": scheduler.get_status(),
            "win_task": get_windows_task_status(task_name, force_refresh=force_ref),
        })

    @app.route("/api/scheduler/win_task/register", methods=["POST"])
    def api_win_task_register():
        data = request.get_json(silent=True) or {}
        cfg = load_config()
        ar = cfg.get("auto_refresh") or {}
        task_name = str(data.get("win_task_name") or ar.get("win_task_name") or "BookTracker每日抓書").strip()
        daily_time = str(data.get("win_task_time") or ar.get("win_task_time") or "20:00").strip()
        res = register_windows_task(task_name=task_name, daily_time=daily_time, logger=logger)
        if res.get("ok"):
            save_config({"auto_refresh": {"win_task_name": task_name, "win_task_time": daily_time}})
            return jsonify(res)
        return jsonify(res), 400

    @app.route("/api/scheduler/win_task/remove", methods=["POST"])
    def api_win_task_remove():
        data = request.get_json(silent=True) or {}
        cfg = load_config()
        ar = cfg.get("auto_refresh") or {}
        task_name = str(data.get("win_task_name") or ar.get("win_task_name") or "BookTracker每日抓書").strip()
        res = remove_windows_task(task_name=task_name, logger=logger)
        return jsonify(res), (200 if res.get("ok") else 400)

    # /api/logs/*、/api/rules/manifest、/api/rules/evaluate、/api/scrapers/doujin、/api/jobs/*、/api/media/*、/api/backup/*
    # 已於 v4.14.0 拆解至 routes/ 獨立 Blueprint 模組並透過 register_blueprints() 統一掛載。

    # ==================== 特別關注 / 黑名單 / 系列分流 / 條碼槍 / 統計 / 分享包 / Excel 備份（v3.0.0） ====================
    def _mutate_rule(section: str, data: Dict[str, Any]):
        action = str(data.get("action") or "add").lower()
        cfg = load_config()
        default_sec = (
            {"series": [], "authors": [], "illustrators": [], "keywords": []}
            if section == "vip_watch"
            else {"series": [], "authors": [], "illustrators": [], "keywords": [], "publishers": [], "genres": []}
        )
        sec = dict(cfg.get(section) or default_sec)
        for k in default_sec:
            if not isinstance(sec.get(k), list):
                sec[k] = []

        if section == "blacklist" and action == "set_genres":
            genres_in = data.get("genres")
            if not isinstance(genres_in, list):
                return jsonify({"ok": False, "error": "genres 必須為陣列"}), 400
            clean_g = []
            seen_g = set()
            for g in genres_in:
                gs = str(g or "").strip()
                if gs and gs not in seen_g:
                    seen_g.add(gs)
                    clean_g.append(gs)
            sec["genres"] = clean_g
            saved = save_config({section: sec})
            logger.success("SYSTEM", "rules.blacklist.set_genres", f"已更新黑名單官方分類排除：{', '.join(clean_g) or '（無）'}")
            return jsonify({"ok": True, section: saved.get(section)})

        field = str(data.get("field") or "series").lower()
        value = str(data.get("value") or "").strip()
        allowed_fields = ("series", "authors", "illustrators", "keywords") if section == "vip_watch" else ("series", "authors", "illustrators", "keywords", "publishers", "genres")
        if field not in allowed_fields or not value:
            return jsonify({"ok": False, "error": "規則類型或內容不可為空"}), 400
        if field == "publishers":
            value = normalize_publisher(value) or value
        lst = list(sec.get(field) or [])
        if action == "remove":
            lst = [x for x in lst if str(x).strip().lower() != value.lower()]
        else:
            if not any(str(x).strip().lower() == value.lower() for x in lst):
                lst.append(value)
        sec[field] = lst
        saved = save_config({section: sec})
        label = "特別關注" if section == "vip_watch" else "黑名單"
        op_label = "移除" if action == "remove" else "新增"
        logger.success("SYSTEM", f"rules.{section}.{action}", f"{label}{op_label}（{field}）：{value}")
        return jsonify({"ok": True, section: saved.get(section)})

    @app.route("/api/rules/vip", methods=["POST"])
    def api_rules_vip():
        return _mutate_rule("vip_watch", request.get_json(force=True) or {})

    @app.route("/api/rules/blacklist", methods=["POST"])
    def api_rules_blacklist():
        return _mutate_rule("blacklist", request.get_json(force=True) or {})

    @app.route("/api/rules/series_target", methods=["POST"])
    def api_rules_series_target():
        """管理單一系列專屬「實體／電子書」分流記憶（第 1 順位）與舊書習慣自動繼承開關（第 2 順位）。"""
        data = request.get_json(force=True) or {}
        action = str(data.get("action") or "set").strip().lower()
        cfg_now = load_config()
        ov_map = dict(cfg_now.get("series_target_overrides") or {})

        if action == "toggle_inherit":
            enabled = bool(data.get("enabled", True))
            saved = save_config({"auto_inherit_series_target": enabled})
            logger.info(
                "RULES",
                "rules.series_target.inherit",
                f"已{'啟用' if enabled else '停用'}「自動繼承既有書單習慣」分流規則（第 2 順位）",
            )
            return jsonify({
                "ok": True,
                "auto_inherit_series_target": bool(saved.get("auto_inherit_series_target", True)),
                "series_target_overrides": saved.get("series_target_overrides") or {},
            })

        raw_series = str(data.get("series") or data.get("title") or "").strip()
        if not raw_series:
            return jsonify({"ok": False, "error": "請提供系列名稱"}), 400
        norm_series = parse_book_title(raw_series).series_name or raw_series
        norm_key = parse_book_title(raw_series).series_key

        if action == "remove":
            removed_keys = []
            for k in list(ov_map.keys()):
                k_sk = parse_book_title(k).series_key
                if k == raw_series or k == norm_series or (norm_key and k_sk == norm_key):
                    ov_map.pop(k, None)
                    removed_keys.append(k)
            saved = save_config({"series_target_overrides": ov_map})
            logger.info("RULES", "rules.series_target.remove", f"已取消系列《{norm_series}》的專屬分流釘選（恢復自動規則）")
            return jsonify({
                "ok": True,
                "series": norm_series,
                "removed": removed_keys,
                "series_target_overrides": saved.get("series_target_overrides") or {},
                "auto_inherit_series_target": bool(saved.get("auto_inherit_series_target", True)),
            })

        target = str(data.get("target") or "").strip().lower()
        if target not in ("physical", "ebook"):
            return jsonify({"ok": False, "error": "目標分流僅限 physical 或 ebook"}), 400
        # 避免同系列異名重複鍵，先移除舊同義鍵
        for k in list(ov_map.keys()):
            if norm_key and parse_book_title(k).series_key == norm_key and k != norm_series:
                ov_map.pop(k, None)
        ov_map[norm_series] = target
        saved = save_config({"series_target_overrides": ov_map})
        tgt_label = "📦 實體待購" if target == "physical" else "📱 電子書待購"
        logger.success("RULES", "rules.series_target.set", f"已釘選系列《{norm_series}》後續一律歸類為「{tgt_label}」")
        return jsonify({
            "ok": True,
            "series": norm_series,
            "target": target,
            "series_target_overrides": saved.get("series_target_overrides") or {},
            "auto_inherit_series_target": bool(saved.get("auto_inherit_series_target", True)),
        })

    @app.route("/api/barcode/status", methods=["GET"])
    def api_barcode_status():
        cfg = load_config()
        gas_url = (cfg.get("gas_url") or "").strip()
        gas_tok = (cfg.get("gas_token") or "").strip()
        mobile_url = ""
        if gas_url:
            sep = "&" if "?" in gas_url else "?"
            mobile_url = f"{gas_url}{sep}page=mobile" + (f"&token={gas_tok}" if gas_tok else "")
        return jsonify({
            "ok": True,
            "hardware": barcode_scanner.get_status(),
            "recent_scans": barcode_scanner.get_recent_scans(30),
            "config": cfg.get("barcode_scanner") or {},
            "mobile_url": mobile_url,
        })

    @app.route("/api/barcode/mode", methods=["POST"])
    def api_barcode_mode():
        """即時切換並將條碼槍掃描模式（confirm/auto/test）與自動彈窗偏好寫入主程式 config.json。"""
        data = request.get_json(force=True) or {}
        patch: Dict[str, Any] = {}
        if "scan_mode" in data:
            sm = str(data.get("scan_mode") or "").strip().lower()
            if sm not in ("confirm", "auto", "test"):
                return jsonify({"ok": False, "error": f"不支援的條碼掃描模式：{sm}"}), 400
            patch["scan_mode"] = sm
            patch["auto_transfer_on_scan"] = (sm == "auto")
        if "auto_popup_verify" in data:
            patch["auto_popup_verify"] = bool(data.get("auto_popup_verify"))
        if not patch:
            return jsonify({"ok": False, "error": "沒有可更新的條碼設定欄位"}), 400
        saved = save_config({"barcode_scanner": patch})
        bs_saved = saved.get("barcode_scanner") or {}
        mode_labels = {"confirm": "🟡 手動確認模式", "auto": "🟢 自動入庫模式", "test": "🧪 測試／純查詢模式"}
        if "scan_mode" in patch:
            logger.info("BARCODE", "barcode.mode_change", f"條碼掃描模式已切換為：{mode_labels.get(patch['scan_mode'], patch['scan_mode'])}（已寫入 config.json）")
        return jsonify({"ok": True, "barcode_scanner": bs_saved})

    @app.route("/api/ui_prefs", methods=["POST"])
    def api_ui_prefs():
        """將介面篩選偏好（如多選出版社）直接記憶在主程式目錄 config.json，不再依賴瀏覽器。"""
        data = request.get_json(force=True) or {}
        patch: Dict[str, Any] = {}
        if "selected_publishers" in data and isinstance(data["selected_publishers"], list):
            patch["selected_publishers"] = [str(x) for x in data["selected_publishers"] if str(x).strip()]
        saved = save_config({"ui_prefs": patch}) if patch else load_config()
        return jsonify({"ok": True, "ui_prefs": saved.get("ui_prefs") or {}})

    @app.route("/api/barcode/scan", methods=["POST"])
    def api_barcode_scan():
        data = request.get_json(force=True) or {}
        code = str(data.get("barcode") or "").strip()
        scan_mode = data.get("scan_mode") if "scan_mode" in data else None
        auto_tr = data.get("auto_transfer") if "auto_transfer" in data else None
        res = handle_scanned_barcode(
            code,
            source="manual_ui",
            auto_transfer_override=auto_tr,
            scan_mode_override=scan_mode,
        )
        barcode_scanner.record_scan_result(res)
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.route("/api/barcode/lookup_keyword", methods=["POST"])
    def api_barcode_lookup_keyword():
        """手動錄入／核對視窗跨全來源搜尋範本（誠品・金石堂・博客來快取・Google Books・openBD 日本・我的書單），不合併來源供逐店比對資料量。"""
        data = request.get_json(force=True) or {}
        keyword = str(data.get("keyword") or "").strip()
        isbn = normalize_isbn(str(data.get("isbn") or ""))
        if not keyword:
            return jsonify({"ok": False, "error": "請輸入要搜尋的書名或 ISBN 關鍵字"}), 400
        cfg = load_config()
        res = lookup_barcode_online(keyword, isbn, cfg, compare_all=True)
        cands = res.get("candidates") or []
        per_src = res.get("per_source_counts") or {}
        summary_str = "｜".join(f"{k}:{v}" for k, v in per_src.items() if v > 0) or "0 筆"
        logger.info(
            "BARCODE",
            "barcode.lookup_keyword",
            f"多書店範本搜尋「{keyword}」（原條碼 {isbn or '無'}）：共 {len(cands)} 筆（{summary_str}）",
        )
        return jsonify({
            "ok": True,
            "best": res.get("best"),
            "candidates": cands,
            "sources_tried": res.get("sources_tried") or [],
            "per_source_counts": per_src,
        })

    @app.route("/api/barcode/commit_new", methods=["POST"])
    def api_barcode_commit_new():
        """將核對完成的清單外新書錄入「已購買清單(新)（實體／電子書）」或「待購買清單／電子書待購」，或確認轉移待購命中書（v4.3.3 全面本地優先毫秒入庫）。"""
        data = request.get_json(force=True) or {}
        mode = str(data.get("mode") or "new_purchased")
        try:
            gas = get_gas()
            state = storage.get_kv("sheet_state") or {}
            use_lf = _can_use_local_first(state, explicit=bool(data.get("local_first")))
            today_str = datetime.now().strftime("%Y-%m-%d")

            if mode == "transfer_wishlist":
                bk = str(data.get("book_key") or "").strip()
                src = str(data.get("source_sheet") or "both")
                scan_id = str(data.get("scan_id") or "").strip()
                if use_lf:
                    found_rows: List[Dict[str, Any]] = []
                    for lf, src_tag in (("wishlist", "physical"), ("ebook_wishlist", "ebook")):
                        if src not in ("both", src_tag):
                            continue
                        kept = []
                        for x in (state.get(lf) or []):
                            if str(x.get("辨識鍵") or x.get("書名") or "").strip() == bk and not found_rows:
                                found_rows.append((src_tag, dict(x)))
                            else:
                                kept.append(x)
                        state[lf] = kept
                    if not found_rows:
                        return jsonify({
                            "ok": False,
                            "already_moved": True,
                            "error": "這本書在本機待購買清單已不存在（可能已經轉入已購買），請按「🔄 同步試算表」確認！",
                        }), 409
                    src_tag, mv = found_rows[0]
                    _local_merge_purchased_rows(state, [{
                        "title": mv.get("書名", data.get("title", "")),
                        "volume_label": mv.get("集數", ""),
                        "edition": mv.get("版本", "普通版"),
                        "author": mv.get("作者", ""),
                        "publisher": mv.get("出版社", ""),
                        "publish_date": mv.get("出版日", ""),
                        "list_price": mv.get("定價", ""),
                        "sale_price": mv.get("優惠價", ""),
                        "store": mv.get("書店來源", ""),
                        "url": mv.get("連結", ""),
                        "added_date": mv.get("加入日期", today_str),
                        "note": mv.get("備註", ""),
                        "media_type": mv.get("載體類型") or ("電子書" if src_tag == "ebook" else "實體書"),
                        "circle": mv.get("社團", ""),
                        "isbn": mv.get("ISBN", ""),
                        "book_key": bk,
                        "record_id": str(mv.get("系統ID") or ""),
                        "purchased_date": today_str,
                    }], today_str)
                    _save_sheet_state_with_meta(state)
                    op = sync_engine.enqueue({
                        "op": "transfer",
                        "sheet_type": src,
                        "source_sheet": src,
                        "book_key": bk,
                        "book_keys": [bk],
                        "orig_title": str(mv.get("書名") or data.get("title") or bk),
                        "record_id": str(mv.get("系統ID") or ""),
                    })
                    if scan_id:
                        barcode_scanner.patch_scan_result(
                            scan_id,
                            {
                                "status": "transferred",
                                "reverted": False,
                                "message": "⚡ 已秒速轉移至「已購買清單(新)」並排隊同步雲端（若為誤刷可按右側「↩️ 誤刷復原」一鍵退回）",
                            },
                        )
                    logger.success("BARCODE", "barcode.confirm_transfer.local", f"⚡ 手動確認秒轉移至已購買：{data.get('title', bk)}（排隊同步雲端）")
                    return jsonify({
                        "ok": True,
                        "local_first": True,
                        "op_id": op["op_id"],
                        "result": {"transferred": 1},
                        "destination": "已購買清單(新)",
                        "sync_status": sync_engine.get_status(),
                    })

                res = gas.transfer_purchased([bk], source_sheet=src)
                if int(res.get("transferred") or 0) == 0:
                    refresh_sheet_state_safe()
                    if scan_id:
                        barcode_scanner.patch_scan_result(
                            scan_id,
                            {
                                "status": "already_purchased",
                                "message": "⚠️ 雲端待購清單已無此書（可能已由手機端轉入已購買），已為您同步最新表單！",
                            },
                        )
                    return jsonify({
                        "ok": False,
                        "already_moved": True,
                        "error": "這本書在雲端試算表已不在待購買清單中（可能已由手機端轉入已購買），已自動為您同步最新表單！",
                    }), 409
                # 立即更新本機快取並背景刷新
                for lf in ("wishlist", "ebook_wishlist"):
                    if src in ("both", "physical" if lf == "wishlist" else "ebook"):
                        kept = []
                        for x in (state.get(lf) or []):
                            if str(x.get("辨識鍵") or x.get("書名") or "").strip() == bk:
                                mv = dict(x)
                                mv["購買日期"] = today_str
                                state.setdefault("purchased", []).append(mv)
                            else:
                                kept.append(x)
                        state[lf] = kept
                storage.set_kv("sheet_state", state)
                _schedule_bg_sheet_refresh()
                if scan_id:
                    barcode_scanner.patch_scan_result(
                        scan_id,
                        {
                            "status": "transferred",
                            "reverted": False,
                            "message": "已確認轉移至「已購買清單(新)」（若為誤刷可按右側「↩️ 誤刷復原」一鍵退回）",
                        },
                    )
                logger.success("BARCODE", "barcode.confirm_transfer", f"手動確認轉移至已購買：{data.get('title', bk)}")
                return jsonify({"ok": True, "result": res, "destination": "已購買清單(新)"})

            book = data.get("book") or {}
            title = str(book.get("title") or data.get("title") or "").strip()
            if not title:
                return jsonify({"ok": False, "error": "請填寫書名"}), 400
            cfg = load_config()
            phys_pubs, ebook_pubs, def_target = _routing_cfg(cfg)
            raw_note = str(book.get("note") or data.get("note") or "").strip()
            if mode == "new_purchased_ebook":
                if "電子書" not in raw_note:
                    raw_note = f"[電子書] {raw_note}".strip()
            elif not raw_note:
                raw_note = "條碼掃描核對入庫"

            item = BookItem.from_raw(
                {
                    "title": title,
                    "author": book.get("author") or "",
                    "illustrator": book.get("illustrator") or data.get("illustrator") or "",
                    "publisher": book.get("publisher") or data.get("publisher") or "",
                    "publish_date": book.get("publish_date") or "",
                    "list_price": book.get("list_price") or data.get("price") or "",
                    "sale_price": book.get("sale_price") or data.get("price") or "",
                    "store": book.get("store") or "實體條碼入庫",
                    "url": book.get("url") or "",
                    "image_url": book.get("image_url") or "",
                    "note": raw_note,
                    "edition": book.get("edition") or "",
                    "isbn": normalize_isbn(str(book.get("isbn") or data.get("isbn") or "")),
                    "is_ebook": (mode == "new_purchased_ebook"),
                },
                physical_publishers=phys_pubs,
                ebook_publishers=ebook_pubs,
                default_target_sheet=def_target,
            )
            # 尊重使用者於核對視窗手動調整的集數與版本
            manual_vol = str(book.get("volume_label") if book.get("volume_label") is not None else data.get("volume_label") or "").strip()
            if manual_vol:
                item.volume_label = manual_vol
                try:
                    item.volume_num = float(manual_vol)
                except ValueError:
                    pass
            manual_ed = str(book.get("edition") or "").strip()
            if manual_ed:
                item.edition = manual_ed
                item.is_special = manual_ed != "普通版"
                ed_tag = "special" if item.is_special else "normal"
                vol_tag = f"v{item.volume_label}" if item.volume_label else "v0"
                item.book_key = f"{item.series_key}::{vol_tag}::{ed_tag}"

            payload = item.to_dict()
            rec_id = generate_record_id()
            payload["record_id"] = rec_id
            # v5.0.15：統一旗標註冊表（尊重使用者勾選／取消；未明確傳入時依嚴格規則偵測）
            bc_flag_in = dict(book)
            if "signed_book" not in bc_flag_in and "signed_book" in data:
                bc_flag_in["signed_book"] = data.get("signed_book")
            if "completed_book" not in bc_flag_in and "completed_book" in data:
                bc_flag_in["completed_book"] = data.get("completed_book")
            bc_flags, _ = resolve_book_flag_updates(existing_row=None, orig_title=title, new_title=title, incoming=bc_flag_in, auto_lock=True)
            payload["signed_book"] = bc_flags.get("signed_book", "")
            payload["completed_book"] = bc_flags.get("completed_book", "")

            if mode == "new_wishlist":
                target_sheet = str(data.get("target_sheet") or "auto").strip()
                actual_target = target_sheet if target_sheet in ("physical", "ebook") else item.target_sheet
                dest_label = "待購買清單" if actual_target == "physical" else "電子書待購買清單"
                payload["target_sheet"] = actual_target
                payload["media_type"] = "電子書" if actual_target == "ebook" else "實體書"
                force_dup = bool(data.get("force_allow_duplicates", False))
                if use_lf:
                    res = _local_add_wishlist_rows(state, [payload], target_sheet=actual_target, today_str=today_str, force_allow_duplicates=force_dup)
                    dup_skipped = (int(res.get("added") or 0) == 0 and int(res.get("skipped") or 0) > 0)
                    matched_t = (res.get("matched_titles") or [""])[0]
                    matched_i = (res.get("matched_isbns") or [""])[0]
                    if dup_skipped:
                        reason = f"書庫中已有同 ISBN 或辨識鍵之書籍《{matched_t or item.title}》" + (f"（ISBN {matched_i}）" if matched_i else "")
                        logger.warn("BARCODE", "barcode.commit_wishlist.duplicate_skipped", f"⚠️ 錄入「{dest_label}」未新增：《{item.title}》— {reason}")
                        return jsonify({
                            "ok": True,
                            "local_first": True,
                            "duplicate_skipped": True,
                            "matched_existing_title": matched_t,
                            "matched_existing_isbn": matched_i,
                            "skipped_reason": reason,
                            "result": res,
                            "book": payload,
                            "destination": dest_label,
                            "sync_status": sync_engine.get_status(),
                        })
                    _save_sheet_state_with_meta(state)
                    op = sync_engine.enqueue({
                        "op": "upsert",
                        "sheet_type": actual_target,
                        "target_sheet": actual_target,
                        "book": payload,
                        "books": [payload],
                        "force_allow_duplicates": force_dup,
                        "record_id": rec_id,
                        "orig_title": item.title,
                    })
                    logger.success("BARCODE", "barcode.commit_wishlist.local", f"⚡ 核對後秒加入「{dest_label}」：《{item.title}》（ISBN {item.isbn}｜排隊同步雲端）")
                    return jsonify({
                        "ok": True,
                        "local_first": True,
                        "duplicate_skipped": False,
                        "op_id": op["op_id"],
                        "result": res,
                        "book": payload,
                        "destination": dest_label,
                        "sync_status": sync_engine.get_status(),
                    })
                res = gas.add_books([payload], target_sheet=target_sheet, force_allow_duplicates=force_dup)
                cache_key = "wishlist" if actual_target == "physical" else "ebook_wishlist"
                state.setdefault(cache_key, []).append({
                    "書名": item.title,
                    "集數": item.volume_label,
                    "版本": item.edition,
                    "作者": item.author,
                    "出版社": item.publisher,
                    "出版日": item.publish_date,
                    "定價": item.list_price or "",
                    "優惠價": item.sale_price or "",
                    "書店來源": item.store,
                    "連結": item.url,
                    "加入日期": today_str,
                    "備註": item.note,
                    "載體類型": payload["media_type"],
                    "ISBN": item.isbn,
                    "辨識鍵": item.book_key,
                    "系統ID": rec_id,
                    "簽名書": payload.get("signed_book", ""),
                    "完結": payload.get("completed_book", ""),
                })
                storage.set_kv("sheet_state", state)
                _schedule_bg_sheet_refresh()
                logger.success("BARCODE", "barcode.commit_wishlist", f"核對後加入「{dest_label}」：《{item.title}》（ISBN {item.isbn}）")
                return jsonify({"ok": True, "result": res, "book": payload, "destination": dest_label})

            # new_purchased 或 new_purchased_ebook -> 寫入「已購買清單(新)」
            payload["purchased_date"] = today_str
            payload["media_type"] = "電子書" if mode == "new_purchased_ebook" else "實體書"
            kind_label = "已購買清單(新)（電子書）" if mode == "new_purchased_ebook" else "已購買清單(新)（實體書）"
            if use_lf:
                res = _local_merge_purchased_rows(state, [payload], today_str)
                dup_skipped = (
                    int(res.get("added") or 0) == 0
                    and int(res.get("upgraded_dual") or 0) == 0
                    and int(res.get("skipped") or 0) > 0
                )
                matched_t = (res.get("matched_titles") or [""])[0]
                matched_i = (res.get("matched_isbns") or [""])[0]
                if dup_skipped:
                    reason = f"已購買清單已有同 ISBN 或辨識鍵書籍《{matched_t or item.title}》" + (f"（ISBN {matched_i}）" if matched_i else "")
                    logger.warn("BARCODE", "barcode.commit_new.duplicate_skipped", f"⚠️ 錄入「{kind_label}」未新增：《{item.title}》— {reason}")
                    return jsonify({
                        "ok": True,
                        "local_first": True,
                        "duplicate_skipped": True,
                        "matched_existing_title": matched_t,
                        "matched_existing_isbn": matched_i,
                        "skipped_reason": reason,
                        "result": res,
                        "book": payload,
                        "destination": kind_label,
                        "sync_status": sync_engine.get_status(),
                    })
                _save_sheet_state_with_meta(state)
                op = sync_engine.enqueue({
                    "op": "upsert",
                    "sheet_type": "purchased",
                    "book": payload,
                    "books": [payload],
                    "record_id": rec_id,
                    "orig_title": item.title,
                })
                if item.image_url:
                    ckey = cover_key_for_book(isbn=item.isbn, book_key=item.book_key, title=item.title, record_id=rec_id)
                    if ckey:
                        def _bg_barcode_cov(_h, u=item.image_url, k=ckey, t_lbl=item.title):
                            loc_u, _ = save_cover_from_url_or_page(u, k, overwrite=False)
                            if loc_u:
                                _bump_local_data_seq()
                                logger.info("MEDIA", "barcode.cover_cached", f"🖼️ 條碼入庫背景封面下載完成：《{t_lbl}》")
                        job_manager.submit(
                            kind="cover_fetch_barcode",
                            label=f"下載條碼入庫封面：《{item.title}》",
                            fn=_bg_barcode_cov,
                            module="MEDIA",
                        )
                logger.success("BARCODE", "barcode.commit_new.local", f"⚡ 核對後秒錄入「{kind_label}」：《{item.title}》（ISBN {item.isbn}｜排隊同步雲端）")
                return jsonify({
                    "ok": True,
                    "local_first": True,
                    "duplicate_skipped": False,
                    "upgraded_dual": bool(res.get("upgraded_dual")),
                    "matched_existing_title": matched_t,
                    "op_id": op["op_id"],
                    "result": res,
                    "book": payload,
                    "destination": kind_label,
                    "sync_status": sync_engine.get_status(),
                })

            res = gas.merge_purchased([payload])
            _local_merge_purchased_rows(state, [payload], today_str)
            storage.set_kv("sheet_state", state)
            _schedule_bg_sheet_refresh()
            logger.success("BARCODE", "barcode.commit_new", f"核對後錄入「{kind_label}」：《{item.title}》（ISBN {item.isbn}）")
            return jsonify({"ok": True, "result": res, "book": payload, "destination": kind_label})
        except GasClientError as exc:
            logger.error("BARCODE", "barcode.commit_fail", f"條碼入庫寫入試算表失敗：{exc}")
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/barcode/clear", methods=["POST"])
    def api_barcode_clear():
        barcode_scanner.clear_recent_scans()
        return jsonify({"ok": True})

    @app.route("/api/rules/extra_sheets", methods=["POST"])
    def api_rules_extra_sheets():
        """v3.0.0：儲存自動偵測到的額外試算表分頁歸類（ignore / tracking_only / wishlist / purchased）並同步讀取。"""
        data = request.get_json(force=True) or {}
        roles = data.get("extra_sheet_roles")
        if not isinstance(roles, dict):
            return jsonify({"ok": False, "error": "extra_sheet_roles 必須為字典"}), 400
        saved = save_config({"extra_sheet_roles": roles})
        clean_roles = saved.get("extra_sheet_roles") or {}
        need_names = [k for k, v in clean_roles.items() if v in ("tracking_only", "wishlist", "purchased")]
        fetched_counts: Dict[str, int] = {}
        gas = get_gas()
        if gas.is_configured() and need_names:
            try:
                ex_res = gas.read_extra_sheets(need_names)
                ex_map = ex_res.get("extra_sheets") if isinstance(ex_res, dict) else {}
                if isinstance(ex_map, dict):
                    legacy_now = storage.get_kv("legacy_data") or {}
                    legacy_now["extra_sheets"] = ex_map
                    storage.set_kv("legacy_data", legacy_now)
                    fetched_counts = {k: len(v or []) for k, v in ex_map.items()}
            except GasClientError as exc:
                logger.warn("SYSTEM", "rules.extra_sheets.fetch_warn", f"動態讀取額外分頁失敗（請確認 GAS 已升級至 v3.0.0）：{exc}")
        logger.success("SYSTEM", "rules.extra_sheets.save", f"已更新額外試算表分頁歸類（啟用 {len(need_names)} 個分頁）")
        return jsonify({"ok": True, "extra_sheet_roles": clean_roles, "fetched_counts": fetched_counts})

    @app.route("/api/rules/series_status", methods=["POST"])
    def api_rules_series_status():
        """v3.0.0：設定追蹤系列狀態（ongoing / completed / paused / dropped）。"""
        data = request.get_json(force=True) or {}
        raw_series = str(data.get("series") or "").strip()
        status = str(data.get("status") or "ongoing").strip().lower()
        if not raw_series:
            return jsonify({"ok": False, "error": "請提供系列名稱"}), 400
        if status not in ("ongoing", "completed", "paused", "dropped"):
            return jsonify({"ok": False, "error": "無效的系列狀態"}), 400
        cfg_now = load_config()
        st_map = dict(cfg_now.get("series_statuses") or {})
        if status == "ongoing":
            st_map.pop(raw_series, None)
        else:
            st_map[raw_series] = status
        saved = save_config({"series_statuses": st_map})
        lbl = {"ongoing": "🟢 追更中", "completed": "🏆 已完結", "paused": "⏸️ 暫緩補坑", "dropped": "🚫 已棄坑"}[status]
        logger.info("BOOKS", "rules.series_status", f"已將《{raw_series}》狀態設為「{lbl}」")
        return jsonify({"ok": True, "series_statuses": saved.get("series_statuses") or {}})

    @app.route("/api/rules/ignored_similar_pair", methods=["POST"])
    def api_rules_ignored_similar_pair():
        """標記一組疑似同名系列為「非同系列（不再顯示）」，或隨時回溯還原（單筆／全部）。"""
        data = request.get_json(force=True) or {}
        action = str(data.get("action") or "add").strip().lower()
        cfg_now = load_config()
        cur_pairs = list(cfg_now.get("ignored_similar_pairs") or [])

        if action == "clear":
            saved = save_config({"ignored_similar_pairs": []})
            logger.info("BOOKS", "rules.ignored_similar.clear", "已還原全部「非同系列」排除紀錄")
            return jsonify({"ok": True, "ignored_similar_pairs": saved.get("ignored_similar_pairs") or []})

        sa = str(data.get("series_a") or "").strip()
        sb = str(data.get("series_b") or "").strip()
        if not sa or not sb or sa == sb:
            return jsonify({"ok": False, "error": "請提供兩個不同的系列名稱"}), 400

        def _sig(x: str, y: str):
            kx = parse_book_title(x).series_key or x.lower()
            ky = parse_book_title(y).series_key or y.lower()
            return tuple(sorted((kx, ky)))

        target_sig = _sig(sa, sb)
        if action == "remove":
            kept = [p for p in cur_pairs if not (isinstance(p, list) and len(p) == 2 and _sig(str(p[0]), str(p[1])) == target_sig)]
            saved = save_config({"ignored_similar_pairs": kept})
            logger.info("BOOKS", "rules.ignored_similar.remove", f"已回溯還原非同系列排除：《{sa}》 ≠ 《{sb}》")
            return jsonify({"ok": True, "ignored_similar_pairs": saved.get("ignored_similar_pairs") or []})

        if not any(isinstance(p, list) and len(p) == 2 and _sig(str(p[0]), str(p[1])) == target_sig for p in cur_pairs):
            cur_pairs.append([sa, sb])
        saved = save_config({"ignored_similar_pairs": cur_pairs})
        logger.info("BOOKS", "rules.ignored_similar.add", f"已排除非同系列配對（不再顯示）：《{sa}》 ≠ 《{sb}》")
        return jsonify({"ok": True, "ignored_similar_pairs": saved.get("ignored_similar_pairs") or []})

    @app.route("/api/rules/reviewed_series", methods=["POST"])
    def api_rules_reviewed_series():
        """v3.0.3：標記／取消標記追蹤系列「✅ 已巡視確認（無須合併）」，同步記憶於 config.json 並可寫入試算表備註。"""
        data = request.get_json(force=True) or {}
        action = str(data.get("action") or "toggle").strip().lower()
        cfg_now = load_config()
        cur_list = list(cfg_now.get("reviewed_series") or [])

        if action == "clear":
            saved = save_config({"reviewed_series": []})
            logger.info("BOOKS", "rules.reviewed_series.clear", "已清空全部「已巡視」追蹤系列標記")
            state_now = storage.get_kv("sheet_state", {}) or {}
            idx = _build_index_for_cfg(saved, state_now, storage.get_kv("legacy_data"))
            return jsonify({"ok": True, "reviewed_series": [], "tracked_summary": idx["tracked_list"]})

        series = str(data.get("series") or "").strip()
        if not series:
            return jsonify({"ok": False, "error": "請提供系列名稱"}), 400
        exists = any(s.lower() == series.lower() for s in cur_list)
        if action == "remove" or (action == "toggle" and exists):
            cur_list = [s for s in cur_list if s.lower() != series.lower()]
            is_now = False
        else:
            if not exists:
                cur_list.append(series)
            is_now = True
        saved = save_config({"reviewed_series": cur_list})
        state_now = storage.get_kv("sheet_state", {}) or {}
        idx = _build_index_for_cfg(saved, state_now, storage.get_kv("legacy_data"))
        logger.info("BOOKS", "rules.reviewed_series", f"{'已標記已巡視' if is_now else '已取消已巡視標記'}：《{series}》")
        return jsonify({
            "ok": True,
            "series": series,
            "is_reviewed": is_now,
            "reviewed_series": saved.get("reviewed_series") or [],
            "tracked_summary": idx["tracked_list"],
        })

    @app.route("/api/sheet/normalize_candidates", methods=["GET"])
    def api_sheet_normalize_candidates():
        """v3.0.3 / v4.1.0 / v4.15.0 / v5.0.9：取得書名／集數一致化整理群組（聯動系列關係中心作品群組、決策紀錄與續作／前作／外傳規則）。"""
        include_wl = request.args.get("include_wishlist", "1") != "0"
        cfg = load_config()
        state = storage.get_kv("sheet_state", {}) or {}
        ignored = list(cfg.get("normalized_ignored_groups") or [])
        norm_hashes: Dict[str, str] = {}
        series_groups_list: List[Dict[str, Any]] = []
        separated_pairs: set[str] = set()
        try:
            from core.db.repositories.decisions_repo import DecisionsRepository
            from core.db.repositories.series_repo import SeriesRepository
            dec_repo = DecisionsRepository()
            norm_hashes = dec_repo.get_normalized_book_hashes()
            series_groups_list = SeriesRepository().list_groups_with_members()
            for d in dec_repo.list_decisions():
                if str(d.get("decision_type") or "") in ("series_distinct", "series_franchise"):
                    dk = str(d.get("decision_key") or "").strip()
                    if dk:
                        separated_pairs.add(dk)
        except Exception:
            pass
        res = find_similar_book_groups(
            state,
            include_wishlist=include_wl,
            ignored_groups=ignored,
            normalized_book_hashes=norm_hashes,
            series_groups=series_groups_list,
            separated_pair_keys=separated_pairs,
        )
        return jsonify({
            "ok": True,
            **res,
            "ignored_groups": ignored,
            "series_aliases": cfg.get("series_aliases") or {},
        })

    @app.route("/api/sheet/normalize_ignore", methods=["POST"])
    def api_sheet_normalize_ignore():
        """v4.1.0 / v4.2.0：將單筆或多筆整理精靈群組標記為「✅ 已整理完成／不再顯示」，或一鍵還原。"""
        data = request.get_json(force=True) or {}
        action = str(data.get("action") or "add").strip().lower()
        cfg = load_config()
        cur = list(cfg.get("normalized_ignored_groups") or [])
        if action == "clear":
            saved = save_config({"normalized_ignored_groups": []})
            logger.info("BOOKS", "normalize.ignore.clear", "已清空書名一致化整理精靈的所有已排除群組")
            return jsonify({"ok": True, "ignored_groups": saved.get("normalized_ignored_groups") or []})

        raw_groups = data.get("groups")
        if action == "add" and isinstance(raw_groups, list) and raw_groups:
            nxt = list(cur)
            added_labels = []
            now_s = datetime.now().strftime("%Y-%m-%d %H:%M")
            for g in raw_groups:
                if not isinstance(g, dict):
                    continue
                gk = str(g.get("key") or "").strip().lower()
                if not gk:
                    continue
                glbl = str(g.get("label") or gk).strip()
                nxt = [x for x in nxt if str(x.get("key") or "").lower() != gk]
                nxt.insert(0, {
                    "key": gk,
                    "label": glbl,
                    "book_count": int(g.get("book_count") or 0),
                    "dup_count": int(g.get("dup_count") or 0),
                    "ignored_at": now_s,
                })
                added_labels.append(glbl)
            if not added_labels:
                return jsonify({"ok": False, "error": "缺少有效群組識別鍵 key"}), 400
            saved = save_config({"normalized_ignored_groups": nxt})
            logger.success("BOOKS", "normalize.ignore.batch_add", f"已批次標記 {len(added_labels)} 組群組為已整理完成（{', '.join(added_labels[:4])}）")
            return jsonify({"ok": True, "added_count": len(added_labels), "ignored_groups": saved.get("normalized_ignored_groups") or []})

        key = str(data.get("key") or "").strip().lower()
        label = str(data.get("label") or key).strip()
        book_count = int(data.get("book_count") or 0)
        dup_count = int(data.get("dup_count") or 0)
        if not key:
            return jsonify({"ok": False, "error": "缺少群組識別鍵 key"}), 400
        if action == "remove":
            nxt = [x for x in cur if str(x.get("key") or "").lower() != key]
            saved = save_config({"normalized_ignored_groups": nxt})
            logger.info("BOOKS", "normalize.ignore.remove", f"已將整理群組「{label}」還原回待整理清單")
            return jsonify({"ok": True, "ignored_groups": saved.get("normalized_ignored_groups") or []})
        nxt = [x for x in cur if str(x.get("key") or "").lower() != key]
        nxt.insert(0, {
            "key": key,
            "label": label,
            "book_count": book_count,
            "dup_count": dup_count,
            "ignored_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        })
        saved = save_config({"normalized_ignored_groups": nxt})
        logger.success("BOOKS", "normalize.ignore.add", f"已標記群組「{label}」為書名一致化已整理完成（日後不再重複顯示）")
        return jsonify({"ok": True, "ignored_groups": saved.get("normalized_ignored_groups") or []})

    @app.route("/api/sheet/normalize_books", methods=["POST"])
    def api_sheet_normalize_books():
        """
        v3.0.3：三階段手動確認書名／集數一致化批次寫回。
        1. 單次呼叫 GAS batch_update_books 同步更新書名、集數、版本與重算辨識鍵（book_key）。
        2. 立即更新本機快取並自動清理已不再需要的舊 series_aliases 別名轉換規則。
        3. 重新彙整縮減追蹤系列，若 sync_tracked=True 一併寫回試算表「追蹤系列」分頁。
        """
        data = request.get_json(force=True) or {}
        items = data.get("items") or []
        delete_items = data.get("delete_items") or []
        sync_tracked = bool(data.get("sync_tracked", True))
        cleanup_aliases = bool(data.get("cleanup_aliases", True))
        mark_series_completed = bool(data.get("mark_series_completed", False))
        completed_series_name = str(data.get("completed_series_name") or "").strip()
        if not isinstance(items, list):
            items = []
        if not isinstance(delete_items, list):
            delete_items = []
        if not items and not delete_items:
            return jsonify({"ok": False, "error": "沒有任何待更新或待刪除的書籍項目"}), 400
        ok_f, err_f = _ensure_outbox_flushed_for_heavy_op("書名／集數一致化整理精靈")
        if not ok_f:
            return jsonify({"ok": False, "pending_flush_failed": True, "error": err_f}), 409

        cfg = load_config()
        phys_pubs, ebook_pubs, def_target = _routing_cfg(cfg)
        state = storage.get_kv("sheet_state") or {}

        # 1. 整理「待永久刪除」的單列指紋（先刪除再更新，避免先排序導致列號位移誤刪）
        gas_delete_items: List[Dict[str, Any]] = []
        deleted_sheets: set = set()
        for dit in delete_items:
            if not isinstance(dit, dict):
                continue
            stype = str(dit.get("sheet_type") or "purchased").strip().lower()
            if stype not in ("purchased", "physical", "ebook"):
                continue
            orig_title = str(dit.get("orig_title") or dit.get("title") or "").strip()
            orig_isbn = normalize_isbn(str(dit.get("orig_isbn") or dit.get("isbn") or ""))
            orig_key = str(dit.get("book_key") or orig_title).strip()
            try:
                row_num = int(dit.get("row_num") or 0)
            except Exception:
                row_num = 0
            orig_date = str(dit.get("orig_date") or dit.get("date") or "").strip()
            orig_price = dit.get("orig_price")
            if orig_price in (None, ""):
                orig_price = dit.get("sale_price")
            orig_note = str(dit.get("orig_note") or dit.get("note") or "").strip()
            if not (orig_title or orig_isbn or orig_key or row_num):
                continue
            deleted_sheets.add(stype)
            gas_delete_items.append({
                "sheet_type": stype,
                "row_num": row_num,
                "book_key": orig_key,
                "orig_title": orig_title,
                "orig_isbn": orig_isbn,
                "orig_date": orig_date,
                "orig_price": "" if orig_price in (None, "") else orig_price,
                "orig_note": orig_note,
            })

        # 2. 整理「待修改書名／集數」清單
        gas_items: List[Dict[str, Any]] = []
        local_patches: List[Dict[str, Any]] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            stype = str(it.get("sheet_type") or "purchased").strip().lower()
            if stype not in ("purchased", "physical", "ebook"):
                continue
            orig_title = str(it.get("orig_title") or "").strip()
            orig_isbn = normalize_isbn(str(it.get("orig_isbn") or ""))
            orig_key = str(it.get("book_key") or orig_title).strip()
            new_title = str(it.get("new_title") or "").strip()
            new_vol = str(it.get("new_volume_label") if it.get("new_volume_label") is not None else "").strip()
            new_ed = str(it.get("new_edition") or "").strip()
            try:
                row_num = int(it.get("row_num") or 0)
            except Exception:
                row_num = 0
            orig_date = str(it.get("orig_date") or it.get("date") or "").strip()
            orig_price = it.get("orig_price")
            if orig_price in (None, ""):
                orig_price = it.get("sale_price")
            orig_note = str(it.get("orig_note") or it.get("note") or "").strip()
            if not new_title:
                continue

            # 以新書名、新集數與版本重算標準辨識鍵（book_key）
            tmp_item = BookItem.from_raw(
                {"title": new_title, "edition": new_ed or ""},
                physical_publishers=phys_pubs,
                ebook_publishers=ebook_pubs,
                default_target_sheet=def_target,
            )
            if new_vol:
                tmp_item.volume_label = new_vol
            if new_ed:
                tmp_item.edition = new_ed
                tmp_item.is_special = new_ed != "普通版"
            ed_tag = "special" if tmp_item.is_special else "normal"
            vol_tag = f"v{tmp_item.volume_label}" if tmp_item.volume_label else "v0"
            new_book_key = f"{tmp_item.series_key}::{vol_tag}::{ed_tag}"

            new_series = str(it.get("new_series_name") or it.get("new_series") or "").strip() or tmp_item.series_name
            updates = {
                "title": new_title,
                "volume_label": tmp_item.volume_label,
                "edition": tmp_item.edition or "普通版",
                "book_key": new_book_key,
                "series_name": new_series,
            }
            # v5.0.15：透過統一旗標註冊表（BOOK_FLAG_FIELDS）同時處理 signed_book（Y 簽名書）與 completed_book（Z 完結）：
            # 若前端整理精靈明確送出該鍵則嚴格尊重使用者勾選／取消；否則自動偵測原／新書名鎖存。
            flag_upd_init, _ = resolve_book_flag_updates(
                existing_row=None,
                orig_title=orig_title,
                new_title=new_title,
                incoming=it,
                auto_lock=True,
            )
            updates.update(flag_upd_init)
            # v3.0.5：採單次原子請求 batch_normalize_and_delete，於記憶體同時定位刪除與更新，保留精準 row_num！
            gas_items.append({
                "sheet_type": stype,
                "row_num": row_num,
                "book_key": orig_key,
                "orig_title": orig_title,
                "orig_isbn": orig_isbn,
                "orig_date": orig_date,
                "orig_price": "" if orig_price in (None, "") else orig_price,
                "orig_note": orig_note,
                "updates": updates,
            })
            local_patches.append({
                "sheet_type": stype,
                "row_num": row_num,
                "book_key": orig_key,
                "orig_title": orig_title,
                "orig_isbn": orig_isbn,
                "orig_date": orig_date,
                "orig_note": orig_note,
                "updates": updates,
                "_raw_item": dict(it),
            })

        if not gas_items and not gas_delete_items:
            return jsonify({"ok": False, "error": "沒有有效的書名變更或刪除項目"}), 400

        def _find_local_row_idx(rows_list: List[Dict[str, Any]], stype_k: str, spec: Dict[str, Any], skip_set: set) -> int:
            rnum = int(spec.get("row_num") or 0)
            ot = str(spec.get("orig_title") or "").strip()
            ok = str(spec.get("book_key") or "").strip()
            oi = normalize_isbn(str(spec.get("orig_isbn") or ""))
            od = str(spec.get("orig_date") or "").strip()
            on = str(spec.get("orig_note") or "").strip()
            date_field = "購買日期" if stype_k == "purchased" else "出版日"
            if rnum >= 2:
                for idx_r, r in enumerate(rows_list):
                    if idx_r in skip_set:
                        continue
                    if int(r.get("_row") or 0) == rnum and (not ot or str(r.get("書名") or "").strip() == ot):
                        return idx_r
            if ot and (od or oi or on):
                for idx_r, r in enumerate(rows_list):
                    if idx_r in skip_set:
                        continue
                    if str(r.get("書名") or "").strip() != ot:
                        continue
                    if od and str(r.get(date_field) or "").strip() != od:
                        continue
                    if oi and normalize_isbn(str(r.get("ISBN") or "")) != oi:
                        continue
                    if on and str(r.get("備註") or "").strip() != on:
                        continue
                    return idx_r
            if ot and ok:
                for idx_r, r in enumerate(rows_list):
                    if idx_r in skip_set:
                        continue
                    if str(r.get("書名") or "").strip() == ot and str(r.get("辨識鍵") or r.get("書名") or "").strip() == ok:
                        return idx_r
            if oi:
                for idx_r, r in enumerate(rows_list):
                    if idx_r in skip_set:
                        continue
                    if normalize_isbn(str(r.get("ISBN") or "")) == oi:
                        return idx_r
            if ot:
                for idx_r, r in enumerate(rows_list):
                    if idx_r in skip_set:
                        continue
                    if str(r.get("書名") or "").strip() == ot:
                        return idx_r
            return -1

        pre_rev = int(state.get("revision") or 0)
        field_map = {"purchased": "purchased", "physical": "wishlist", "ebook": "ebook_wishlist"}

        # 預先於寫入前擷取完整原始欄位與修改前原值，供成功後寫入「♻️ 操作還原中心」與 Local-First 佇列
        snap_restore_rows: List[Dict[str, Any]] = []
        snap_revert_updates: List[Dict[str, Any]] = []
        pre_del_indices: Dict[str, set] = {"purchased": set(), "physical": set(), "ebook": set()}
        lf_delete_ops: List[Dict[str, Any]] = []
        all_deletes_have_rid = True
        for dspec in gas_delete_items:
            st_k = dspec["sheet_type"]
            rows = state.get(field_map[st_k]) or []
            hit_d = _find_local_row_idx(rows, st_k, dspec, pre_del_indices[st_k])
            if hit_d >= 0:
                pre_del_indices[st_k].add(hit_d)
                r_del = dict(rows[hit_d])
                snap_restore_rows.append({"sheet_type": st_k, "row": r_del})
                rid_d = str(r_del.get("系統ID") or "").strip()
                if not rid_d:
                    all_deletes_have_rid = False
                lf_delete_ops.append({
                    "op": "delete",
                    "sheet_type": st_k,
                    "record_id": rid_d,
                    "book_key": str(r_del.get("辨識鍵") or dspec.get("book_key") or r_del.get("書名") or "").strip(),
                    "title": str(r_del.get("書名") or dspec.get("orig_title") or "").strip(),
                    "orig_title": str(r_del.get("書名") or dspec.get("orig_title") or "").strip(),
                    "orig_isbn": normalize_isbn(str(r_del.get("ISBN") or dspec.get("orig_isbn") or "")),
                    "rollback_row": r_del,
                    "single_only": True,
                })
            else:
                all_deletes_have_rid = False

        pre_upd_indices: Dict[str, set] = {k: set(v) for k, v in pre_del_indices.items()}
        lf_patch_items: List[Dict[str, Any]] = []
        for pspec in local_patches:
            st_k = pspec["sheet_type"]
            rows = state.get(field_map[st_k]) or []
            hit_u = _find_local_row_idx(rows, st_k, pspec, pre_upd_indices[st_k])
            if hit_u >= 0:
                pre_upd_indices[st_k].add(hit_u)
                r_orig = rows[hit_u]
                upd = pspec["updates"]
                flag_upd_row, flag_rev_row = resolve_book_flag_updates(
                    existing_row=r_orig,
                    orig_title=str(r_orig.get("書名") or pspec.get("orig_title") or ""),
                    new_title=str(upd.get("title") or ""),
                    incoming=pspec.get("_raw_item"),
                    auto_lock=True,
                    preserve_existing=True,
                )
                upd.update(flag_upd_row)
                rid_u = str(r_orig.get("系統ID") or "").strip()
                rev_u_norm: Dict[str, Any] = {
                    "title": str(r_orig.get("書名") or pspec.get("orig_title") or ""),
                    "volume_label": str(r_orig.get("集數") or ""),
                    "edition": str(r_orig.get("版本") or "普通版"),
                    "book_key": str(r_orig.get("辨識鍵") or pspec.get("book_key") or ""),
                    "series_name": str(r_orig.get("系列名") or ""),
                }
                rev_u_norm.update(flag_rev_row)
                snap_revert_updates.append({
                    "sheet_type": st_k,
                    "record_id": rid_u,
                    "book_key": upd["book_key"],
                    "orig_title": upd["title"],
                    "orig_isbn": normalize_isbn(str(r_orig.get("ISBN") or pspec.get("orig_isbn") or "")),
                    "updates": rev_u_norm,
                })
                lf_patch_items.append({
                    "sheet_type": st_k,
                    "record_id": rid_u,
                    "book_key": str(r_orig.get("辨識鍵") or pspec.get("book_key") or "").strip(),
                    "orig_title": str(r_orig.get("書名") or pspec.get("orig_title") or "").strip(),
                    "orig_isbn": normalize_isbn(str(r_orig.get("ISBN") or pspec.get("orig_isbn") or "")),
                    "updates": dict(upd),
                })

        # v5.0.12：全面升級 Local-First 毫秒回存 ＋ CloudWriteGateway 摺疊推送（若含無系統ID 舊列刪除則自動安全降級走單次原子同步）
        use_lf_norm = _can_use_local_first(state, explicit=bool(data.get("local_first"))) and (
            (not gas_delete_items) or all_deletes_have_rid
        )

        try:
            gas = get_gas()
            del_res: Dict[str, Any] = {"deleted": len(lf_delete_ops) if use_lf_norm else 0}
            upd_res: Dict[str, Any] = {"updated": len(lf_patch_items) if use_lf_norm else 0}

            if not use_lf_norm:
                if gas_delete_items and gas_items:
                    # v3.0.5 單次原子合併：同一次 HTTP 完成刪除＋改名，徹底杜絕半套狀態
                    combo_res = gas.batch_normalize_and_delete(gas_items, gas_delete_items) or {}
                    upd_res = {"updated": combo_res.get("updated", len(gas_items)), "revision": combo_res.get("revision")}
                    del_res = {"deleted": combo_res.get("deleted", len(gas_delete_items)), "revision": combo_res.get("revision")}
                elif gas_delete_items:
                    del_res = gas.batch_delete_books(gas_delete_items) or {"deleted": 0}
                elif gas_items:
                    upd_res = gas.batch_update_books(gas_items) or {"updated": 0}

            # 立即更新本機 sheet_state 快取（先精準刪除、再套用更新）
            if gas_delete_items:
                for st_k, dset in pre_del_indices.items():
                    if dset:
                        rows = state.get(field_map[st_k]) or []
                        state[field_map[st_k]] = [r for idx_r, r in enumerate(rows) if idx_r not in dset]

            if local_patches:
                touched_ids: Dict[str, set] = {"purchased": set(), "physical": set(), "ebook": set()}
                for pspec in local_patches:
                    st_k = pspec["sheet_type"]
                    rows = state.get(field_map[st_k]) or []
                    hit_i = _find_local_row_idx(rows, st_k, pspec, touched_ids[st_k])
                    if hit_i >= 0:
                        touched_ids[st_k].add(hit_i)
                        upd = pspec["updates"]
                        rows[hit_i]["書名"] = upd["title"]
                        rows[hit_i]["集數"] = upd["volume_label"]
                        rows[hit_i]["版本"] = upd["edition"]
                        rows[hit_i]["辨識鍵"] = upd["book_key"]
                        if upd.get("series_name"):
                            rows[hit_i]["系列名"] = upd["series_name"]
                        for fspec in BOOK_FLAG_FIELDS:
                            fk = str(fspec["key"])
                            if fk in upd:
                                rows[hit_i][str(fspec["sheet_col"])] = upd[fk]
                        # v4.15.0：自動寫入決策紀錄（record_id + title_hash），避免已整理過書籍下次重複浮出
                        try:
                            rid_norm = str(rows[hit_i].get("系統ID") or "").strip()
                            if rid_norm:
                                from core.db.repositories.decisions_repo import DecisionsRepository
                                DecisionsRepository().mark_book_normalized(
                                    rid_norm,
                                    upd["title"],
                                    upd.get("series_name") or str(rows[hit_i].get("系列名") or ""),
                                    upd.get("volume_label") or "",
                                )
                        except Exception:
                            pass

            latest_rev = upd_res.get("revision") or del_res.get("revision")
            if latest_rev:
                state["revision"] = latest_rev
            _save_sheet_state_with_meta(state)

            undo_id = ""
            if snap_restore_rows or snap_revert_updates:
                lbl_parts = []
                if snap_revert_updates:
                    lbl_parts.append(f"改名 {len(snap_revert_updates)} 本")
                if snap_restore_rows:
                    lbl_parts.append(f"刪除 {len(snap_restore_rows)} 本")
                sample_names = [
                    str(x["row"].get("書名") or "") for x in snap_restore_rows[:2]
                ] + [
                    str(x["updates"].get("title") or "") for x in snap_revert_updates[:2]
                ]
                u_rec = _push_undo_snapshot(
                    op_type="normalize",
                    label=f"🧹 整理精靈（{'・'.join(lbl_parts)}）",
                    summary="、".join([s for s in sample_names if s][:3]),
                    restore_rows=snap_restore_rows,
                    revert_updates=snap_revert_updates,
                )
                undo_id = u_rec["id"]

            if use_lf_norm:
                for del_op in lf_delete_ops:
                    sync_engine.enqueue(del_op)
                if lf_patch_items:
                    sync_engine.enqueue({
                        "op": "batch_patch",
                        "sheet_type": "mixed",
                        "items": lf_patch_items,
                        "orig_title": f"書名一致化 {len(lf_patch_items)} 本",
                    })
                if get_gas().is_configured():
                    sync_engine.enqueue_hidden_table("decisions", reason="normalize_books", delay_sec=6.0)

            # v5.0.10 方案 B：已全面廢除 series_aliases，不再保留舊別名轉換規則
            cleaned_aliases: List[str] = []

            # v4.12.4 / v5.0.12：若本批整理勾選「連動將追蹤系列設為 🏆 已完結」，寫入 series_statuses 並統一經 CloudWriteGateway P3 推送
            marked_series_done = ""
            if mark_series_completed:
                target_sn = completed_series_name
                if not target_sn:
                    for pspec in local_patches:
                        if pspec["updates"].get("completed_book") == "是":
                            target_sn = str(pspec["updates"].get("series_name") or "").strip()
                            if target_sn:
                                break
                if target_sn:
                    next_statuses = dict(cfg.get("series_statuses") or {})
                    if next_statuses.get(target_sn) != "completed":
                        next_statuses[target_sn] = "completed"
                        cfg = save_config({"series_statuses": next_statuses})
                        if gas.is_configured():
                            sync_engine.enqueue_settings_backup(reason="normalize_series_completed", delay_sec=5.0)
                    marked_series_done = target_sn

            # 重新彙整追蹤系列並同步更新本機 state["tracked"]（立即清除 0 本舊追蹤列）與雲端試算表
            legacy_now = storage.get_kv("legacy_data")
            idx = _build_index_for_cfg(cfg, state, legacy_now)
            today_str_n = datetime.now().strftime("%Y-%m-%d")
            state["tracked"] = [
                {
                    "啟用追蹤": bool(t.get("enabled", True)),
                    "系列名": t.get("series_name") or "",
                    "目前最高集數": t.get("max_volume_label") or "",
                    "追蹤來源": t.get("sources") or "",
                    "待買冊數": int(t.get("wishlist_count") or 0),
                    "已買冊數": int(t.get("bought_count") or 0),
                    "最新更新日": today_str_n,
                    "備註": t.get("note") or "",
                    "已合併舊名稱": t.get("merged_aliases_str") or "",
                    "作品群組": t.get("work_group") or "",
                }
                for t in (idx.get("tracked_list") or [])
            ]
            _save_sheet_state_with_meta(state)
            tracked_synced = False
            if sync_tracked and gas.is_configured():
                if use_lf_norm:
                    sync_engine.enqueue_tracked_series(idx["tracked_list"], reason="normalize_books", delay_sec=5.0)
                    tracked_synced = True
                else:
                    try:
                        t_res = gas.sync_tracked_series(idx["tracked_list"])
                        if isinstance(t_res, dict) and t_res.get("revision"):
                            state["revision"] = t_res["revision"]
                            _save_sheet_state_with_meta(state)
                        tracked_synced = True
                    except GasClientError as exc:
                        logger.warn("SERIES", "sheet.normalize.sync_tracked_warn", f"書名一致化成功，但同步追蹤系列失敗：{exc}")

            if (not use_lf_norm) and gas_delete_items:
                job_manager.submit(
                    kind="sheet_refresh_post_normalize",
                    label="整理精靈刪除後重讀雲端狀態",
                    fn=lambda _h: refresh_sheet_state_safe(),
                    lock_key="sheet_refresh_safe",
                    module="SYNC",
                )

            updated_cnt = int(upd_res.get("updated", len(gas_items))) if gas_items else 0
            deleted_cnt = int(del_res.get("deleted", len(gas_delete_items))) if gas_delete_items else 0
            del_titles = [d["orig_title"] for d in gas_delete_items if d.get("orig_title")]
            signed_cnt = sum(1 for p in local_patches if p["updates"].get("signed_book") == "是")
            comp_cnt = sum(1 for p in local_patches if p["updates"].get("completed_book") == "是")
            flag_note = ""
            if signed_cnt or comp_cnt:
                fparts = []
                if signed_cnt:
                    fparts.append(f"簽名書 {signed_cnt} 本")
                if comp_cnt:
                    fparts.append(f"完結卷 {comp_cnt} 本")
                flag_note = f"（含 {'、'.join(fparts)}）"
            detail_parts = []
            if del_titles:
                detail_parts.append("永久刪除：" + "、".join(del_titles[:10]))
            logger.success(
                "SERIES",
                "sheet.normalize_books.local" if use_lf_norm else "sheet.normalize_books.done",
                (
                    f"⚡ 書名一致化本機秒存完成（排隊同步雲端）：更新 {updated_cnt} 本{flag_note}、刪除 {deleted_cnt} 本，追蹤系列現為 {len(idx['tracked_list'])} 個"
                    if use_lf_norm
                    else f"書名／集數整理完成：更新 {updated_cnt} 本{flag_note}、刪除 {deleted_cnt} 本，追蹤系列現為 {len(idx['tracked_list'])} 個"
                ),
                "\n".join(detail_parts),
            )
            return jsonify({
                "ok": True,
                "local_first": use_lf_norm,
                "updated": updated_cnt,
                "deleted": deleted_cnt,
                "undo_id": undo_id,
                "cleaned_aliases": cleaned_aliases,
                "series_aliases": cfg.get("series_aliases") or {},
                "series_statuses": cfg.get("series_statuses") or {},
                "marked_series_completed": marked_series_done,
                "tracked_count": len(idx["tracked_list"]),
                "tracked_synced": tracked_synced,
                "tracked_summary": idx["tracked_list"],
                "sync_status": sync_engine.get_status(),
            })
        except GasClientError as exc:
            reconcile = _reconcile_after_write_error(get_gas(), pre_rev, "整理精靈寫入")
            logger.error("BOOKS", "sheet.normalize_books.error", f"書名／集數整理寫入失敗：{exc}", reconcile.get("message", ""))
            return jsonify({"ok": False, "error": str(exc), "reconcile": reconcile}), 400

    @app.route("/api/sheet/undo_history", methods=["GET"])
    def api_sheet_undo_history():
        """v3.0.5：列出本機最近 15 筆表單更動還原點（Undo 回收筒）。"""
        hist = list(storage.get_kv("sheet_undo_history") or [])
        items_out = []
        for h in hist:
            items_out.append({
                "id": h.get("id", ""),
                "created_at": h.get("created_at", ""),
                "op_type": h.get("op_type", ""),
                "label": h.get("label", ""),
                "summary": h.get("summary", ""),
                "count": int(h.get("count") or 0),
                "restored": bool(h.get("restored", False)),
                "restored_at": h.get("restored_at", ""),
                "restore_rows_count": len(h.get("restore_rows") or []),
                "revert_updates_count": len(h.get("revert_updates") or []),
                "revert_moves_count": sum(len(m.get("items") or []) for m in (h.get("revert_moves") or [])),
                "deleted_titles": [
                    str((x.get("row") or {}).get("書名") or "")
                    for x in (h.get("restore_rows") or [])[:8]
                ],
                "updated_titles": [
                    f"{x.get('orig_title', '')} ↩️ {(x.get('updates') or {}).get('title', '')}"
                    for x in (h.get("revert_updates") or [])[:8]
                    if (x.get("updates") or {}).get("title")
                ],
            })
        return jsonify({"ok": True, "history": items_out})

    @app.route("/api/sheet/undo_restore", methods=["POST"])
    def api_sheet_undo_restore():
        """v3.0.5：從本機還原點一鍵救回誤刪書籍（補回完整 15 欄）或還原修改前的書名／欄位／分頁。"""
        data = request.get_json(force=True) or {}
        snap_id = str(data.get("id") or "").strip()
        hist = list(storage.get_kv("sheet_undo_history") or [])
        target = next((h for h in hist if h.get("id") == snap_id), None)
        if not target:
            return jsonify({"ok": False, "error": "找不到該筆還原紀錄（可能已被較新操作取代）"}), 404
        if target.get("restored"):
            return jsonify({"ok": False, "error": "這筆紀錄已經還原過囉，避免重複補回！"}), 400

        restore_rows = list(target.get("restore_rows") or [])
        revert_updates = list(target.get("revert_updates") or [])
        revert_moves = list(target.get("revert_moves") or [])
        if not (restore_rows or revert_updates or revert_moves):
            return jsonify({"ok": False, "error": "此紀錄沒有可還原的項目"}), 400
        state = storage.get_kv("sheet_state") or {}
        # v5.0.12：純欄位／搬移還原（無列補回）改走 Local-First 毫秒還原 ＋ CloudWriteGateway；含列補回保留同步確保順序安全
        if (not restore_rows) and _can_use_local_first(state, explicit=bool(data.get("local_first"))):
            fmap_u = {"purchased": "purchased", "physical": "wishlist", "ebook": "ebook_wishlist"}
            col_map_u = {
                "purchased_date": "購買日期", "title": "書名", "volume_label": "集數", "edition": "版本",
                "author": "作者", "illustrator": "繪師", "publisher": "出版社", "publish_date": "出版日",
                "list_price": "定價", "sale_price": "優惠價", "store": "書店來源", "url": "連結",
                "note": "備註", "media_type": "載體類型", "read_status": "閱讀進度", "rating": "個人評分",
                "location": "書櫃位置", "condition": "書況", "loan_status": "借閱狀態", "circle": "社團",
                "isbn": "ISBN", "book_key": "辨識鍵", "series_name": "系列名", "signed_book": "簽名書",
                "completed_book": "完結", "work_group": "作品群組",
            }
            reverted_upd_cnt = 0
            if revert_updates:
                for ru in revert_updates:
                    st_k = str(ru.get("sheet_type") or "purchased").lower()
                    rows = state.get(fmap_u.get(st_k, "purchased")) or []
                    rid_r = str(ru.get("record_id") or "").strip()
                    bk_r = str(ru.get("book_key") or "").strip()
                    ot_r = str(ru.get("orig_title") or "").strip()
                    oi_r = normalize_isbn(str(ru.get("orig_isbn") or ""))
                    for row_obj in rows:
                        if (
                            (rid_r and str(row_obj.get("系統ID") or "").strip() == rid_r)
                            or (bk_r and str(row_obj.get("辨識鍵") or row_obj.get("書名") or "").strip() == bk_r)
                            or (oi_r and normalize_isbn(str(row_obj.get("ISBN") or "")) == oi_r)
                            or (ot_r and str(row_obj.get("書名") or "").strip() == ot_r)
                        ):
                            for k_u, v_u in (ru.get("updates") or {}).items():
                                if k_u in col_map_u:
                                    row_obj[col_map_u[k_u]] = v_u
                            break
                    reverted_upd_cnt += 1
                sync_engine.enqueue({
                    "op": "batch_patch",
                    "sheet_type": "mixed",
                    "items": revert_updates,
                    "orig_title": f"還原欄位 {len(revert_updates)} 本",
                })
            reverted_mv_cnt = 0
            for mv in revert_moves:
                mv_items = mv.get("items") or []
                if not mv_items:
                    continue
                fs = str(mv.get("from_sheet") or "physical").lower()
                ts = str(mv.get("to_sheet") or "ebook").lower()
                src_f = fmap_u.get(fs, "wishlist")
                dst_f = fmap_u.get(ts, "ebook_wishlist")
                src_rows = list(state.get(src_f) or [])
                dst_rows = list(state.get(dst_f) or [])
                for mi in mv_items:
                    bk_m = str(mi.get("book_key") or mi.get("title") or "").strip()
                    ot_m = str(mi.get("orig_title") or mi.get("title") or "").strip()
                    for idx_m, row_m in enumerate(src_rows):
                        if (bk_m and str(row_m.get("辨識鍵") or row_m.get("書名") or "").strip() == bk_m) or (ot_m and str(row_m.get("書名") or "").strip() == ot_m):
                            moved_r = src_rows.pop(idx_m)
                            moved_r["載體類型"] = "電子書" if ts == "ebook" else "實體書"
                            dst_rows.append(moved_r)
                            reverted_mv_cnt += 1
                            break
                state[src_f] = src_rows
                state[dst_f] = dst_rows
                sync_engine.enqueue({
                    "op": "move",
                    "from_sheet": fs,
                    "to_sheet": ts,
                    "items": mv_items,
                })
            target["restored"] = True
            target["restored_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            storage.set_kv("sheet_undo_history", hist)
            _save_sheet_state_with_meta(state)
            logger.success(
                "BOOKS",
                "sheet.undo_restore.local",
                f"⚡ 本機秒還原「{target.get('label', '')}」：還原欄位 {reverted_upd_cnt} 本、搬回分頁 {reverted_mv_cnt} 本（排隊同步雲端）",
            )
            return jsonify({
                "ok": True,
                "local_first": True,
                "restored": 0,
                "reverted_updates": reverted_upd_cnt,
                "reverted_moves": reverted_mv_cnt,
                "label": target.get("label", ""),
                "sync_status": sync_engine.get_status(),
            })

        ok_f, err_f = _ensure_outbox_flushed_for_heavy_op("操作還原中心一鍵還原")
        if not ok_f:
            return jsonify({"ok": False, "pending_flush_failed": True, "error": err_f}), 409

        state = storage.get_kv("sheet_state") or {}
        pre_rev = int(state.get("revision") or 0)
        try:
            gas = get_gas()
            restored_cnt = 0
            reverted_upd_cnt = 0
            reverted_mv_cnt = 0
            latest_rev = 0

            if restore_rows:
                r1 = gas.restore_rows(restore_rows) or {}
                restored_cnt = int(r1.get("restored", len(restore_rows)))
                latest_rev = max(latest_rev, int(r1.get("revision") or 0))
            if revert_updates:
                r2 = gas.batch_update_books(revert_updates) or {}
                reverted_upd_cnt = int(r2.get("updated", len(revert_updates)))
                latest_rev = max(latest_rev, int(r2.get("revision") or 0))
            for mv in revert_moves:
                if mv.get("items"):
                    r3 = gas.batch_move_wishlist(mv["from_sheet"], mv["to_sheet"], mv["items"]) or {}
                    reverted_mv_cnt += int(r3.get("moved", len(mv["items"])))
                    latest_rev = max(latest_rev, int(r3.get("revision") or 0))

            target["restored"] = True
            target["restored_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            storage.set_kv("sheet_undo_history", hist)

            # 嘗試向雲端重抓最新完整表單狀態（確保列號 _row 與備註 100% 同步）
            try:
                fresh = gas.get_state()
                if isinstance(fresh, dict):
                    _save_sheet_state_with_meta(fresh)
                    state = fresh
            except Exception:
                # 離線或 mock 測試時就地補回快取
                fmap = {"purchased": "purchased", "physical": "wishlist", "ebook": "ebook_wishlist"}
                for rr in restore_rows:
                    lf = fmap.get(rr.get("sheet_type", "purchased"), "purchased")
                    state.setdefault(lf, []).append(dict(rr.get("row") or {}))
                if latest_rev:
                    state["revision"] = latest_rev
                _save_sheet_state_with_meta(state)

            logger.success(
                "BOOKS",
                "sheet.undo_restore.done",
                f"♻️ 已完成一鍵還原「{target.get('label', '')}」：救回刪除 {restored_cnt} 本、還原欄位 {reverted_upd_cnt} 本、搬回分頁 {reverted_mv_cnt} 本",
            )
            return jsonify({
                "ok": True,
                "restored": restored_cnt,
                "reverted_updates": reverted_upd_cnt,
                "reverted_moves": reverted_mv_cnt,
                "label": target.get("label", ""),
            })
        except GasClientError as exc:
            reconcile = _reconcile_after_write_error(get_gas(), pre_rev, f"還原「{target.get('label', '')}」")
            logger.error("BOOKS", "sheet.undo_restore.error", f"還原失敗：{exc}", reconcile.get("message", ""))
            return jsonify({"ok": False, "error": str(exc), "reconcile": reconcile}), 400

    @app.route("/api/search/global", methods=["GET"])
    def api_search_global():
        """v3.0.0：Ctrl+K 全域速查，毫秒級跨「已購買／實體待購／電子待購／本期新書／追蹤系列」一次搜尋。"""
        q = str(request.args.get("q") or "").strip()
        if not q:
            return jsonify({"ok": True, "query": "", "purchased": [], "wishlist": [], "newbooks": [], "tracked": []})
        ql = q.lower()
        qd = re.sub(r"[^0-9x]", "", ql)
        cfg = load_config()
        state = storage.get_kv("sheet_state", {}) or {}
        latest = storage.get_kv("latest_fetch", {}) or {}
        legacy = storage.get_kv("legacy_data")

        def _hit_row(r: Dict[str, Any]) -> bool:
            isbn = normalize_isbn(str(r.get("ISBN") or r.get("isbn") or "")).lower()
            if len(qd) >= 8 and isbn and qd in isbn:
                return True
            hay = " ".join(
                str(r.get(k) or "")
                for k in (
                    "書名", "title", "作者", "author", "出版社", "publisher",
                    "備註", "note", "ISBN", "isbn",
                    "書櫃位置", "借閱狀態", "社團", "書況", "載體類型", "閱讀進度", "系列名",
                )
            ).lower()
            return ql in hay

        pur_hits = []
        for r in (state.get("purchased") or []):
            if _hit_row(r):
                tags = extract_row_structured_fields(r)
                pur_hits.append({
                    "title": r.get("書名", ""),
                    "publisher": r.get("出版社", ""),
                    "author": r.get("作者", ""),
                    "date": r.get("購買日期", ""),
                    "isbn": r.get("ISBN", ""),
                    "is_ebook": tags["is_ebook"],
                    "read_status": tags["read_status"],
                    "rating": tags["rating"],
                    "location": tags["location"],
                    "condition": tags["condition"],
                    "loan": tags["loan"],
                    "circle": tags.get("circle", ""),
                })
                if len(pur_hits) >= 20:
                    break

        wl_hits = []
        for kind_lbl, arr in (("實體待購", state.get("wishlist") or []), ("電子書待購", state.get("ebook_wishlist") or [])):
            for r in arr:
                if _hit_row(r):
                    wl_hits.append({
                        "sheet": kind_lbl,
                        "title": r.get("書名", ""),
                        "publisher": r.get("出版社", ""),
                        "publish_date": r.get("出版日", ""),
                        "sale_price": r.get("優惠價") or r.get("定價") or "",
                        "isbn": r.get("ISBN", ""),
                    })
                    if len(wl_hits) >= 20:
                        break

        nb_hits = []
        for b in (latest.get("books") or []):
            if _hit_row(b):
                nb_hits.append({
                    "title": b.get("title", ""),
                    "publisher": b.get("publisher", ""),
                    "publish_date": b.get("publish_date", ""),
                    "sale_price": b.get("sale_price", ""),
                    "store": b.get("store", ""),
                    "url": b.get("url", ""),
                })
                if len(nb_hits) >= 15:
                    break

        idx = _build_index_for_cfg(cfg, state, legacy)
        tr_hits = [
            {
                "series_name": t["series_name"],
                "max_volume_label": t.get("max_volume_label", ""),
                "bought_count": t.get("bought_count", 0),
                "wishlist_count": t.get("wishlist_count", 0),
                "status": t.get("status", "ongoing"),
            }
            for t in (idx.get("tracked_list") or [])
            if ql in str(t.get("series_name") or "").lower()
        ][:15]

        return jsonify({
            "ok": True,
            "query": q,
            "purchased": pur_hits,
            "wishlist": wl_hits,
            "newbooks": nb_hits,
            "tracked": tr_hits,
        })

    def fetch_bot_jpy_rate(force: bool = False) -> Dict[str, Any]:
        """v4.4.0：抓取台灣銀行（BOT）官方當日牌告日圓（JPY）匯率（CSV 零認證，每日快取至 SQLite 並記錄 LOG）。"""
        today_s = datetime.now().strftime("%Y-%m-%d")
        cached = storage.get_kv("bot_jpy_rate_cache") or {}
        if not force and cached.get("date") == today_s and cached.get("spot_sell"):
            return dict(cached)
        t0 = time.monotonic()
        try:
            r = requests.get(
                "https://rate.bot.com.tw/xrt/flcsv/0/day",
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
                timeout=8,
            )
            r.raise_for_status()
            text = r.content.decode("utf-8-sig", errors="replace")
            for line in text.splitlines():
                cols = [c.strip() for c in line.split(",")]
                if cols and cols[0].upper() == "JPY" and len(cols) >= 14:
                    def _f(idx: int) -> float:
                        try:
                            return round(float(cols[idx]), 5)
                        except Exception:
                            return 0.0
                    # BOT CSV 欄位: 0=幣別, 2=現金買入, 3=即期買入, 12=現金賣出, 13=即期賣出
                    cash_buy = _f(2)
                    spot_buy = _f(3)
                    cash_sell = _f(12)
                    spot_sell = _f(13)
                    data_out = {
                        "ok": True,
                        "currency": "JPY",
                        "source": "台灣銀行牌告匯率",
                        "date": today_s,
                        "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
                        "cash_buy": cash_buy,
                        "spot_buy": spot_buy,
                        "cash_sell": cash_sell,
                        "spot_sell": spot_sell,
                        "recommended_rate": spot_sell or cash_sell or 0.21,
                    }
                    storage.set_kv("bot_jpy_rate_cache", data_out)
                    logger.info(
                        "SYSTEM",
                        "fx.bot_jpy.fetched",
                        f"💱 已更新台灣銀行日圓牌告匯率（{time.monotonic() - t0:.1f}s）：即期賣出 {spot_sell}／現金賣出 {cash_sell}",
                    )
                    return data_out
        except Exception as exc:
            logger.warn("SYSTEM", "fx.bot_jpy.warn", f"💱 抓取台灣銀行日圓匯率失敗（改沿用快取／預設值）：{exc}")
        if cached.get("spot_sell") or cached.get("cash_sell"):
            return {**cached, "stale": True}
        return {
            "ok": False,
            "currency": "JPY",
            "source": "台灣銀行牌告匯率（離線預設）",
            "date": today_s,
            "fetched_at": "",
            "cash_buy": 0.0,
            "spot_buy": 0.0,
            "cash_sell": 0.0,
            "spot_sell": 0.0,
            "recommended_rate": 0.21,
        }

    @app.route("/api/fx/bot_jpy", methods=["GET"])
    def api_fx_bot_jpy():
        force = request.args.get("force") == "1"
        cfg = load_config()
        res = fetch_bot_jpy_rate(force=force)
        return jsonify({
            **res,
            "ok": bool(res.get("ok", True)),
            "bot": res,
            "user_rate": float(cfg.get("jpy_to_twd_rate") or 0.21),
        })

    @app.route("/api/fx/rate", methods=["POST"])
    def api_fx_save_rate():
        data = request.get_json(force=True) or {}
        try:
            rate = round(float(data.get("jpy_to_twd_rate")), 5)
            if not (0.01 <= rate <= 10.0):
                raise ValueError("匯率須介於 0.01 ～ 10.0")
        except Exception as exc:
            return jsonify({"ok": False, "error": f"日幣匯率格式無效：{exc}"}), 400
        save_config({"jpy_to_twd_rate": rate})
        logger.info("SYSTEM", "fx.rate.save", f"💱 已更新個人預算日幣換算匯率：1 JPY = {rate} TWD")
        return jsonify({"ok": True, "jpy_to_twd_rate": rate})

    @app.route("/api/analytics/overview", methods=["GET"])
    def api_analytics_overview():
        cfg = load_config()
        state = storage.get_kv("sheet_state", {}) or {}
        legacy = storage.get_kv("legacy_data")
        latest = storage.get_kv("latest_fetch", {}) or {}
        user_rate = float(cfg.get("jpy_to_twd_rate") or 0.21)
        stats = compute_collection_stats(
            state,
            monthly_budget_limit=int(cfg.get("monthly_budget_limit") or 0),
            jpy_to_twd_rate=user_rate,
        )
        gaps = detect_volume_gaps(
            state,
            legacy,
            series_statuses=cfg.get("series_statuses") or {},
            series_aliases=cfg.get("series_aliases") or {},
            extra_sheet_roles=cfg.get("extra_sheet_roles") or {},
        )
        upcoming = compute_upcoming_releases(state, latest.get("books") or [], days_ahead=14, vip_cfg=cfg.get("vip_watch"))
        health = storage.get_scraper_health()
        bot_cached = storage.get_kv("bot_jpy_rate_cache") or {}
        if bot_cached.get("date") != datetime.now().strftime("%Y-%m-%d"):
            job_manager.submit(
                kind="fetch_bot_jpy_rate",
                label="更新台銀日圓牌告匯率",
                fn=lambda _h: fetch_bot_jpy_rate(force=False),
                lock_key="bot_jpy_rate",
                module="SYSTEM",
            )
        return jsonify({
            "ok": True,
            "stats": stats,
            "gaps": gaps,
            "upcoming": upcoming,
            "scraper_health": health,
            "jpy_to_twd_rate": user_rate,
            "bot_jpy_rate": bot_cached,
        })

    @app.route("/api/export/excel", methods=["GET"])
    def api_export_excel():
        state = storage.get_kv("sheet_state", {}) or {}
        if not state:
            try:
                gas = get_gas()
                if gas.is_configured():
                    state = gas.get_state()
                    storage.set_kv("sheet_state", state)
            except Exception:
                pass
        out_name = f"BookTracker_藏書備份_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx"
        out_path = get_app_root() / "exports" / out_name
        export_sheets_to_xlsx(state, out_path)
        logger.success("BOOKS", "export.excel", f"已匯出本機 Excel 離線備份：{out_name}")
        return send_file(str(out_path), as_attachment=True, download_name=out_name)

    @app.route("/api/export/share_zip", methods=["POST"])
    def api_export_share_zip():
        out_name = f"BookTracker_分享版_{datetime.now().strftime('%Y%m%d')}.zip"
        out_path = get_app_root() / "exports" / out_name
        try:
            res = build_clean_share_zip(get_app_root(), out_path)
            logger.success(
                "SYSTEM",
                "export.share_zip",
                f"已打包去識別化分享壓縮包：{out_name}（{res['file_count']} 檔，{res['size_bytes']/1024/1024:.1f} MB）",
                f"已安全排除個人項目：{', '.join(res['excluded'])}",
            )
            return jsonify({"ok": True, **res, "filename": out_name})
        except Exception as exc:
            logger.error("SYSTEM", "export.share_zip.error", f"匯出分享壓縮包失敗：{exc}")
            return jsonify({"ok": False, "error": str(exc)}), 500

    @app.route("/api/export/share_zip/download", methods=["GET"])
    def api_download_share_zip():
        exp_dir = get_app_root() / "exports"
        zips = sorted(exp_dir.glob("BookTracker_分享版_*.zip"), key=lambda p: p.stat().st_mtime, reverse=True) if exp_dir.exists() else []
        if not zips:
            return jsonify({"ok": False, "error": "尚未產出分享包，請先按匯出"}), 404
        return send_file(str(zips[0]), as_attachment=True, download_name=zips[0].name)

    @app.route("/api/export/diagnostics", methods=["GET"])
    def api_export_diagnostics():
        report = {
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "app_version": APP_VERSION,
            "sanitized_config": get_sanitized_config(),
            "scraper_health": storage.get_scraper_health(),
            "barcode_hardware": barcode_scanner.get_status(),
            "recent_logs": logger.query(limit=200).get("entries", []),
        }
        body = json.dumps(report, ensure_ascii=False, indent=2)
        fname = f"BookTracker_診斷報告_去識別化_{datetime.now().strftime('%Y%m%d_%H%M')}.json"
        return Response(
            body,
            mimetype="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )

    @app.route("/api/notify/test", methods=["POST"])
    def api_notify_test():
        data = request.get_json(silent=True) or {}
        cfg = load_config()
        if "discord_webhook_url" in data:
            cfg.setdefault("notifications", {})["discord_webhook_url"] = data["discord_webhook_url"]
        res = dispatch_notification(
            cfg,
            f"📚 BookTracker v{APP_VERSION} 一般追書通知測試成功！",
            "當偵測到特別關注新書、追蹤續集或書店異常時，系統就會像這樣主動提醒你。",
            color=0x10B981,
            force_test=True,
        )
        return jsonify({"ok": True, **res})

    @app.route("/api/notify/test_release", methods=["POST"])
    def api_notify_test_release():
        """測試「發售日倒數專屬 Discord Webhook」（獨立頻道，絕不與一般抓書通知混用）。"""
        data = request.get_json(silent=True) or {}
        cfg = load_config()
        if "release_discord_webhook_url" in data:
            cfg.setdefault("notifications", {})["release_discord_webhook_url"] = data["release_discord_webhook_url"]
        res = dispatch_release_countdown_notification(
            cfg,
            f"📅 BookTracker v{APP_VERSION} 發售日倒數專屬通知測試成功！",
            "當特別關注或待購清單的書籍「明天發售／今天發售」時，系統會只透過這個專屬 Webhook 主動提醒您，不會與抓書通知混在一起！",
            color=0xF59E0B,
            force_test=True,
        )
        return jsonify({"ok": True, **res})

    @app.route("/api/notify/check_release_now", methods=["POST"])
    def api_notify_check_release_now():
        res = check_and_dispatch_release_countdown(force_send=True)
        return jsonify(res)

    @app.route("/api/system/check_update", methods=["GET"])
    def api_check_github_update():
        """透過 GitHub Releases API 檢查是否有新版 BookTracker 可下載。"""
        cfg = load_config()
        repo = str(cfg.get("github_repo") or "haruhi9420/BookTracker").strip()
        try:
            resp = requests.get(
                f"https://api.github.com/repos/{repo}/releases/latest",
                headers={"Accept": "application/vnd.github+json", "User-Agent": f"BookTracker/{APP_VERSION}"},
                timeout=7,
            )
            if resp.status_code == 404:
                return jsonify({
                    "ok": True,
                    "current_version": APP_VERSION,
                    "latest_version": APP_VERSION,
                    "has_update": False,
                    "release_url": f"https://github.com/{repo}/releases",
                    "message": "目前尚無發佈紀錄",
                })
            resp.raise_for_status()
            j = resp.json() or {}
            tag = str(j.get("tag_name") or "").lstrip("vV").strip() or APP_VERSION
            has_upd = _parse_semver_tuple(tag) > _parse_semver_tuple(APP_VERSION)
            return jsonify({
                "ok": True,
                "current_version": APP_VERSION,
                "latest_version": tag,
                "has_update": has_upd,
                "release_name": str(j.get("name") or f"v{tag}"),
                "release_url": str(j.get("html_url") or f"https://github.com/{repo}/releases"),
                "published_at": str(j.get("published_at") or "")[:10],
                "notes": str(j.get("body") or "")[:600],
            })
        except Exception as exc:
            return jsonify({"ok": False, "current_version": APP_VERSION, "error": f"無法連線 GitHub 檢查版本：{exc}"}), 400

    # ==================== v4.0.0 Local-First 同步・保護鎖・封面圖庫・行事曆 .ics・每日滴灌 ====================
    @app.route("/api/gas/verify_version", methods=["POST"])
    def api_gas_verify_version():
        """v4.3.2（方案 A）：即時連線檢查雲端 GAS 版本是否與主程式嚴格一致，相符即自動解鎖寫入。"""
        gas = get_gas()
        if not gas.is_configured():
            return jsonify({"ok": False, "error": "尚未設定 Google Apps Script 網址"}), 400
        try:
            rev_info = gas.check_revision() or {}
        except GasClientError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        cloud_ver = str(rev_info.get("version") or "").strip()
        if cloud_ver:
            sync_engine.set_cloud_gas_version(cloud_ver, auto_flush_if_pending=True)
        matched = bool(cloud_ver) and is_gas_version_exact_match(cloud_ver, REQUIRED_GAS_VERSION)
        if matched:
            last_rev_check_ts[0] = time.monotonic()
            logger.success("SYSTEM", "gas.version_verified", f"✅ 雲端 GAS v{cloud_ver} 已符合所需最新版本 v{REQUIRED_GAS_VERSION}，已全站解鎖試算表寫入！")
        else:
            sync_engine._state = "upgrade_required"
            sync_engine._last_error = f"雲端 GAS 為 v{cloud_ver or '未知'}，需更新至最新 GAS v{REQUIRED_GAS_VERSION}"
            logger.warn("SYSTEM", "gas.version_mismatch", sync_engine._last_error)
        st = sync_engine.get_status()
        return jsonify({
            "ok": True,
            "matched": matched,
            "locked": not matched,
            "cloud_gas_version": cloud_ver,
            "expected_gas_version": REQUIRED_GAS_VERSION,
            "required_gas_version": REQUIRED_GAS_VERSION,
            "revision": rev_info.get("revision"),
            "sync": st,
            "sync_status": st,
        })

    @app.route("/api/sync/status", methods=["GET"])
    def api_sync_status():
        st = sync_engine.get_status()
        st["local_data_seq"] = local_data_seq[0]
        return jsonify({"ok": True, "sync": st})

    @app.route("/api/sync/flush", methods=["POST"])
    def api_sync_flush():
        res = sync_engine.flush_now()
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.route("/api/sync/reset_breaker", methods=["POST"])
    def api_sync_reset_breaker():
        """v4.14.0：手動重置雲端寫入閘道斷路器並恢復待上傳佇列重試。"""
        data = request.get_json(silent=True) or {}
        st = sync_engine.reset_breaker(auto_flush=bool(data.get("auto_flush", True)))
        return jsonify({"ok": True, "sync": st})

    @app.route("/api/sync/missing_resolve", methods=["POST"])
    def api_sync_missing_resolve():
        """處理雲端異常消失列：action='confirm_delete' 確認刪除；action='restore' 一鍵從本機主庫補回雲端。"""
        data = request.get_json(force=True) or {}
        action = str(data.get("action") or "confirm_delete").strip().lower()
        missing = sync_engine.get_missing_rows()
        if not missing:
            return jsonify({"ok": True, "resolved": 0})
        if action == "restore":
            try:
                items = [{"sheet_type": m.get("sheet_type", "purchased"), "row": m.get("row") or {}} for m in missing]
                res = get_gas().restore_rows(items)
                sync_engine.clear_missing_rows()
                _schedule_bg_sheet_refresh()
                logger.success("SYNC", "sync.missing.restored", f"已將 {res.get('restored', len(items))} 筆雲端異常消失書籍一鍵補回試算表！")
                return jsonify({"ok": True, "action": "restore", "restored": res.get("restored", len(items))})
            except GasClientError as exc:
                return jsonify({"ok": False, "error": str(exc)}), 400
        sync_engine.clear_missing_rows()
        logger.info("SYNC", "sync.missing.confirmed", f"已確認刪除 {len(missing)} 筆雲端消失書籍並清除警告")
        return jsonify({"ok": True, "action": "confirm_delete", "resolved": len(missing)})

    @app.route("/api/sheet/protection", methods=["POST"])
    def api_sheet_protection():
        """v4.0.0：一鍵啟用／暫時解除試算表分頁保護鎖（待購分頁放行 A 欄勾選）。"""
        data = request.get_json(force=True) or {}
        enabled = bool(data.get("enabled", True))
        ok_f, err_f = _ensure_outbox_flushed_for_heavy_op("切換試算表保護鎖")
        if not ok_f:
            return jsonify({"ok": False, "pending_flush_failed": True, "error": err_f}), 409
        try:
            res = get_gas().set_sheet_protection(enabled)
            state = storage.get_kv("sheet_state") or {}
            state["protection_enabled"] = enabled
            storage.set_kv("sheet_state", state)
            logger.success("BOOKS", "sheet.protection", f"{'🔒 已啟用分頁保護鎖（待購放行 A 欄勾選）' if enabled else '🔓 已暫時解除分頁保護鎖'}")
            return jsonify({"ok": True, "result": res, "protection_enabled": enabled})
        except GasClientError as exc:
            logger.error("BOOKS", "sheet.protection_fail", f"切換分頁保護鎖失敗：{exc}")
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/sheet/cloud_rollback", methods=["GET"])
    def api_sheet_cloud_rollback():
        try:
            limit = int(request.args.get("limit", "40"))
            res = get_gas().get_cloud_rollback(limit=limit)
            return jsonify({"ok": True, **res})
        except GasClientError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/sheet/cloud_rollback/restore", methods=["POST"])
    def api_sheet_cloud_rollback_restore():
        data = request.get_json(force=True) or {}
        row_num = int(data.get("row_num") or 0)
        if row_num < 2:
            return jsonify({"ok": False, "error": "無效的回滾列號"}), 400
        try:
            res = get_gas().restore_cloud_rollback(row_num)
            _schedule_bg_sheet_refresh()
            logger.success("BOOKS", "sheet.cloud_rollback.restore", f"已從雲端回滾庫還原《{res.get('title', '')}》至「{res.get('sheet', '')}」")
            return jsonify({"ok": True, "result": res})
        except GasClientError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/covers/<path:key>", methods=["GET"])
    def api_serve_local_cover(key: str):
        p = resolve_local_cover_path(key)
        if not p:
            return Response(status=404)
        resp = send_file(str(p), mimetype="image/webp")
        resp.headers["Cache-Control"] = "public, max-age=604800"
        return resp

    @app.route("/api/covers/stats", methods=["GET"])
    def api_cover_vault_stats():
        sched = storage.get_kv("orphan_cover_schedule") or {}
        wl = _sync_jp_cover_watchlist()
        active_jp = sum(1 for v in wl.values() if isinstance(v, dict) and not v.get("retired"))
        retired_jp = sum(1 for v in wl.values() if isinstance(v, dict) and v.get("retired"))
        return jsonify({
            "ok": True,
            "vault": get_vault_stats(sched),
            "jp_monitor": {"active_count": active_jp, "retired_count": retired_jp},
        })

    @app.route("/api/covers/jp_monitor/run", methods=["POST"])
    def api_jp_cover_monitor_run():
        """手動或排程觸發一次日文版→台版封面自動升級巡檢（滿 210 天自動停止巡檢）。"""
        data = request.get_json(silent=True) or {}
        res = run_jp_cover_upgrade_patrol(
            force_all=bool(data.get("force_all", False)),
            max_checks=max(1, min(int(data.get("max_checks") or 25), 100)),
        )
        return jsonify(res)

    @app.route("/api/covers/orphans", methods=["GET"])
    def api_cover_orphans():
        """v4.2.0：立即掃描並回傳目前進入 48 小時刪除排程的孤兒封面清單。"""
        res = run_orphan_cover_reconcile(force=True)
        sched = storage.get_kv("orphan_cover_schedule") or {}
        res["vault"] = get_vault_stats(sched)
        return jsonify(res)

    @app.route("/api/covers/orphans/cleanup", methods=["POST"])
    def api_cover_orphans_cleanup():
        """v4.2.0：執行孤兒封面排程掃描；若 force_now=True 則提前立即刪除所有已入排程的閒置圖檔。"""
        data = request.get_json(silent=True) or {}
        force_now = bool(data.get("force_now", False))
        recon = run_orphan_cover_reconcile(force=True)
        if force_now:
            sched = storage.get_kv("orphan_cover_schedule") or {}
            purged = purge_scheduled_orphans_now(sched)
            storage.set_kv("orphan_cover_schedule", purged["schedule_map"])
            if purged["deleted_count"] > 0:
                mb = purged["freed_bytes"] / (1024 * 1024)
                logger.info("MEDIA", "cover_vault.orphan_manual_purge", f"🧹 手動提前清理 {purged['deleted_count']} 張閒置封面圖檔（釋放 {mb:.2f} MB）")
            return jsonify({
                "ok": True,
                "deleted_count": purged["deleted_count"],
                "freed_bytes": purged["freed_bytes"],
                "vault": get_vault_stats(purged["schedule_map"]),
            })
        sched = storage.get_kv("orphan_cover_schedule") or {}
        recon["vault"] = get_vault_stats(sched)
        return jsonify(recon)

    @app.route("/api/books/category_override", methods=["POST"])
    def api_book_category_override():
        """v4.7.0：為單筆、多筆或整個系列手動指定藏書類別（novel / manga / doujin，或空字串/auto恢復自動判定），並同步背景備份至雲端。"""
        data = request.get_json(force=True) or {}
        keys = data.get("keys")
        single_key = str(data.get("key") or data.get("record_id") or data.get("book_key") or "").strip()
        series_names = data.get("series_names")
        single_series = str(data.get("series_name") or "").strip()
        raw_cat = str(data.get("category") or "").strip()
        cat = "auto" if raw_cat.lower() == "auto" else normalize_book_category_value(raw_cat)
        key_list = [str(k).strip() for k in (keys if isinstance(keys, list) else []) if str(k).strip()]
        if single_key and single_key not in key_list:
            key_list.append(single_key)
        ser_list = [str(s).strip() for s in (series_names if isinstance(series_names, list) else []) if str(s).strip()]
        if single_series and single_series not in ser_list:
            ser_list.append(single_series)
        if not key_list and not ser_list:
            return jsonify({"ok": False, "error": "缺少書籍識別鍵或系列名稱"}), 400
        if raw_cat and raw_cat.lower() not in ("", "auto") and not cat:
            return jsonify({"ok": False, "error": f"無效的藏書類別：{raw_cat}"}), 400
        cfg = load_config()
        ov = dict(cfg.get("book_category_overrides") or {})
        sov = dict(cfg.get("series_category_overrides") or {})
        for k in key_list:
            if cat in ("", "auto"):
                ov.pop(k, None)
            else:
                ov[k] = cat
        for s in ser_list:
            if cat in ("", "auto"):
                sov.pop(s, None)
            else:
                sov[s] = cat
        saved = save_config({"book_category_overrides": ov, "series_category_overrides": sov})
        if get_gas().is_configured():
            sync_engine.enqueue_settings_backup(reason="category_override")
            sync_engine.enqueue_hidden_table("category_overrides", reason="category_override", delay_sec=6.0)
        return jsonify({
            "ok": True,
            "book_category_overrides": saved.get("book_category_overrides") or {},
            "series_category_overrides": saved.get("series_category_overrides") or {},
        })

    @app.route("/api/books/custom_categories", methods=["GET", "POST"])
    def api_books_custom_categories():
        """v4.12.0：管理使用者自訂書架分類（新增／改名與換色／刪除並安全轉移或回退），自動同步雲端與手機端。"""
        cfg = load_config()
        cur_list = list(cfg.get("custom_shelf_categories") or [])
        if request.method == "GET":
            return jsonify({"ok": True, "custom_shelf_categories": cur_list})

        data = request.get_json(force=True) or {}
        action = str(data.get("action") or "add").strip().lower()
        valid_colors = {"indigo", "violet", "emerald", "amber", "rose", "sky", "teal", "slate"}
        reserved = {"all", "auto", "novel", "manga", "doujin", "全部", "輕小說", "小說", "漫畫", "同人本", "同人"}

        def _clean_name(v: Any) -> str:
            return str(v or "").replace("[", "").replace("]", "").replace("\r", "").replace("\n", "").strip()[:24]

        def _clean_icon(v: Any) -> str:
            return str(v or "🏷️").strip()[:6] or "🏷️"

        def _clean_color(v: Any) -> str:
            c = str(v or "indigo").strip().lower()
            return c if c in valid_colors else "indigo"

        def _remap_books_category_tags(old_cat_name: str, new_cat_val: str) -> int:
            """當自訂分類改名或刪除時，安全更新本機快取與雲端待同步佇列中的 [分類:old_cat_name] 標籤。"""
            state = storage.get_kv("sheet_state") or {}
            total_changed = 0
            for list_key, st_type in (("purchased", "purchased"), ("wishlist", "physical"), ("ebook_wishlist", "ebook")):
                rows = state.get(list_key) or []
                gas_items: List[Dict[str, Any]] = []
                for r in rows:
                    if not isinstance(r, dict):
                        continue
                    note_raw = str(r.get("備註") or "")
                    parsed_n = parse_book_note_tags(note_raw)
                    if parsed_n.get("book_category") != old_cat_name:
                        continue
                    new_note = update_book_note_tags(note_raw, book_category=new_cat_val)
                    if new_note == note_raw:
                        continue
                    r["備註"] = new_note
                    total_changed += 1
                    gas_items.append({
                        "sheet_type": st_type,
                        "record_id": str(r.get("系統ID") or "").strip(),
                        "book_key": str(r.get("辨識鍵") or r.get("書名") or "").strip(),
                        "orig_title": str(r.get("書名") or "").strip(),
                        "orig_isbn": normalize_isbn(str(r.get("ISBN") or "")),
                        "updates": {"note": new_note},
                    })
                if gas_items and get_gas().is_configured():
                    sync_engine.enqueue({
                        "op": "batch_patch",
                        "sheet_type": st_type,
                        "items": gas_items,
                        "label": f"🏷️ 同步更新 {len(gas_items)} 本書籍分類標籤",
                    })
            if total_changed > 0:
                _save_sheet_state_with_meta(state)
            return total_changed

        b_ov = dict(cfg.get("book_category_overrides") or {})
        s_ov = dict(cfg.get("series_category_overrides") or {})
        touched_books = 0

        if action == "add":
            name = _clean_name(data.get("name"))
            if not name:
                return jsonify({"ok": False, "error": "請輸入分類名稱"}), 400
            if name.lower() in reserved:
                return jsonify({"ok": False, "error": f"「{name}」為系統內建分類保留名稱，請改用其他名稱"}), 400
            if any(str(x.get("name") or "").lower() == name.lower() for x in cur_list):
                return jsonify({"ok": False, "error": f"自訂分類「{name}」已存在"}), 400
            cur_list.append({
                "name": name,
                "icon": _clean_icon(data.get("icon")),
                "color": _clean_color(data.get("color")),
            })
            logger.success("BOOKS", "books.custom_cat.add", f"🏷️ 新增自訂書架分類「{name}」")
        elif action == "update":
            old_name = _clean_name(data.get("old_name") or data.get("name"))
            new_name = _clean_name(data.get("name") or old_name)
            if not old_name or not new_name:
                return jsonify({"ok": False, "error": "缺少分類名稱"}), 400
            if new_name.lower() in reserved:
                return jsonify({"ok": False, "error": f"「{new_name}」為系統內建分類保留名稱"}), 400
            idx = next((i for i, x in enumerate(cur_list) if str(x.get("name") or "") == old_name), -1)
            if idx < 0:
                return jsonify({"ok": False, "error": f"找不到自訂分類「{old_name}」"}), 404
            if new_name.lower() != old_name.lower() and any(
                i != idx and str(x.get("name") or "").lower() == new_name.lower() for i, x in enumerate(cur_list)
            ):
                return jsonify({"ok": False, "error": f"自訂分類「{new_name}」已存在"}), 400
            cur_list[idx] = {
                "name": new_name,
                "icon": _clean_icon(data.get("icon") or cur_list[idx].get("icon")),
                "color": _clean_color(data.get("color") or cur_list[idx].get("color")),
            }
            if new_name != old_name:
                for k, v in list(b_ov.items()):
                    if v == old_name:
                        b_ov[k] = new_name
                for k, v in list(s_ov.items()):
                    if v == old_name:
                        s_ov[k] = new_name
                touched_books = _remap_books_category_tags(old_name, new_name)
            logger.success("BOOKS", "books.custom_cat.update", f"🏷️ 更新自訂書架分類「{old_name}」→「{new_name}」（同步 {touched_books} 本書）")
        elif action == "delete":
            name = _clean_name(data.get("name"))
            if not name:
                return jsonify({"ok": False, "error": "缺少要刪除的分類名稱"}), 400
            new_list = [x for x in cur_list if str(x.get("name") or "") != name]
            if len(new_list) == len(cur_list):
                return jsonify({"ok": False, "error": f"找不到自訂分類「{name}」"}), 404
            cur_list = new_list
            fb_raw = str(data.get("fallback_category") or "auto").strip()
            fb_val = "" if fb_raw.lower() in ("", "auto") else normalize_book_category_value(fb_raw)
            if fb_val == name:
                fb_val = ""
            for k, v in list(b_ov.items()):
                if v == name:
                    if fb_val:
                        b_ov[k] = fb_val
                    else:
                        b_ov.pop(k, None)
            for k, v in list(s_ov.items()):
                if v == name:
                    if fb_val:
                        s_ov[k] = fb_val
                    else:
                        s_ov.pop(k, None)
            touched_books = _remap_books_category_tags(name, fb_val)
            logger.success("BOOKS", "books.custom_cat.delete", f"🗑️ 已刪除自訂分類「{name}」（{touched_books} 本書已安全轉移／回退）")
        else:
            return jsonify({"ok": False, "error": f"不支援的操作：{action}"}), 400

        saved = save_config({
            "custom_shelf_categories": cur_list,
            "book_category_overrides": b_ov,
            "series_category_overrides": s_ov,
        })
        if get_gas().is_configured():
            sync_engine.enqueue_settings_backup(reason="custom_categories")
            sync_engine.enqueue_hidden_table("category_overrides", reason="custom_categories", delay_sec=6.0)
        return jsonify({
            "ok": True,
            "custom_shelf_categories": saved.get("custom_shelf_categories") or [],
            "book_category_overrides": saved.get("book_category_overrides") or {},
            "series_category_overrides": saved.get("series_category_overrides") or {},
            "touched_books": touched_books,
        })

    @app.route("/api/books/series_cover", methods=["POST"])
    def api_books_series_cover():
        """v4.12.2：設定或清除書架套書的「自訂代表封面」（從系列內指定某一本書當代表封面，電腦＋手機同步）。"""
        data = request.get_json(force=True) or {}
        series_name = str(data.get("series_name") or "").strip()
        if not series_name:
            return jsonify({"ok": False, "error": "缺少系列名稱"}), 400
        clear_flag = bool(data.get("clear", False))
        cfg = load_config()
        sco = dict(cfg.get("series_cover_overrides") or {})
        if clear_flag:
            sco.pop(series_name, None)
            logger.info("BOOKS", "books.series_cover.clear", f"↩️ 已清除《{series_name}》自訂系列封面（恢復自動）")
        else:
            book_uid = str(data.get("book_uid") or "").strip()
            cover_key = str(data.get("cover_key") or "").strip()
            cover_url = sanitize_melonbooks_cover_url(str(data.get("cover_url") or "").strip())
            if not (book_uid or cover_key or cover_url):
                return jsonify({"ok": False, "error": "缺少指定的書籍識別碼或封面資訊"}), 400
            sco[series_name] = {
                "book_uid": book_uid,
                "cover_key": cover_key,
                "cover_url": cover_url if cover_url.startswith(("http://", "https://")) else "",
            }
            logger.success("BOOKS", "books.series_cover.set", f"⭐ 已設定《{series_name}》系列代表封面")
        saved = save_config({"series_cover_overrides": sco})
        if get_gas().is_configured():
            sync_engine.enqueue_settings_backup(reason="series_cover")
            sync_engine.enqueue_hidden_table("category_overrides", reason="series_cover", delay_sec=6.0)
        return jsonify({
            "ok": True,
            "series_cover_overrides": saved.get("series_cover_overrides") or {},
        })

    @app.route("/api/covers/override", methods=["POST"])
    def api_cover_override():
        """
        v4.1.0：單本手動修正封面圖（支援：1. 直接圖片網址 / 2. 書店商品頁網址自動擷取主圖 / 3. 本機上傳圖片）。
        成功後立即覆蓋本機 data/covers/<key>.webp、鎖定免被滴灌覆蓋，並將新封面網址同步至雲端精簡索引！
        """
        if request.content_type and "multipart/form-data" in request.content_type.lower():
            title = str(request.form.get("title") or "").strip()
            book_key = str(request.form.get("book_key") or "").strip()
            isbn = normalize_isbn(str(request.form.get("isbn") or ""))
            record_id = str(request.form.get("record_id") or "").strip()
            url_or_page = str(request.form.get("url_or_page") or "").strip()
            uploaded = request.files.get("file")
            raw_bytes = uploaded.read() if uploaded else b""
        else:
            data = request.get_json(silent=True) or {}
            title = str(data.get("title") or "").strip()
            book_key = str(data.get("book_key") or "").strip()
            isbn = normalize_isbn(str(data.get("isbn") or ""))
            record_id = str(data.get("record_id") or "").strip()
            url_or_page = str(data.get("url_or_page") or data.get("cover_url") or "").strip()
            raw_bytes = b""
            b64_img = str(data.get("image_base64") or "").strip()
            if b64_img:
                if "," in b64_img:
                    b64_img = b64_img.split(",", 1)[1]
                try:
                    raw_bytes = base64.b64decode(b64_img)
                except Exception:
                    return jsonify({"ok": False, "error": "圖片 Base64 格式無效"}), 400

        ckey = cover_key_for_book(isbn=isbn, book_key=book_key, title=title, record_id=record_id)
        if not ckey:
            return jsonify({"ok": False, "error": "缺少書籍識別資訊（書名／辨識鍵／ISBN）"}), 400

        local_url: Optional[str] = None
        resolved_img_url = ""
        if raw_bytes:
            saved_p = save_cover_bytes(raw_bytes, ckey, max_width=360, quality=84, overwrite=True)
            if not saved_p:
                return jsonify({"ok": False, "error": "無法解析上傳圖片（請確認為有效 JPG／PNG／WebP 圖檔）"}), 400
            ver = int(saved_p.stat().st_mtime)
            local_url = f"/api/covers/{ckey}.webp?v={ver}"
        elif url_or_page:
            local_url, resolved_img_url = save_cover_from_url_or_page(
                url_or_page,
                ckey,
                isbn=isbn,
                book_key=book_key,
                title=title,
                record_id=record_id,
                overwrite=True,
            )
            if not local_url:
                return jsonify({
                    "ok": False,
                    "error": "無法從該網址擷取有效封面圖片（若為防爬頁面，請直接貼上圖片網址或改用本機圖片上傳）",
                    "resolved_image_url": resolved_img_url,
                }), 400
        else:
            return jsonify({"ok": False, "error": "請輸入圖片網址、書店商品頁網址，或上傳圖片檔"}), 400

        custom_keys = list(storage.get_kv("custom_cover_keys") or [])
        if ckey not in custom_keys:
            custom_keys.append(ckey)
            storage.set_kv("custom_cover_keys", custom_keys)

        if resolved_img_url:
            state = storage.get_kv("sheet_state") or {}
            cov_map = state.setdefault("cover_urls", {})
            if record_id:
                cov_map[record_id] = resolved_img_url
            if isbn:
                cov_map[isbn] = resolved_img_url
            if book_key:
                cov_map[book_key] = resolved_img_url
            storage.set_kv("sheet_state", state)
            if get_gas().is_configured():
                sync_engine.enqueue_cover_urls(
                    [{
                        "record_id": record_id,
                        "book_key": book_key,
                        "isbn": isbn,
                        "title": title,
                        "cover_url": resolved_img_url,
                    }],
                    reason="cover_override",
                )

        logger.success("MEDIA", "cover.override.done", f"🖼️ 已手動修正《{title or ckey}》封面圖並永久鎖定（{ckey}.webp）")
        return jsonify({
            "ok": True,
            "cover_key": ckey,
            "local_cover_url": local_url,
            "resolved_image_url": resolved_img_url,
        })

    cover_src_lock = threading.Lock()

    def _record_and_push_cover_urls(entries: List[Dict[str, Any]], *, async_push: bool = True) -> int:
        """
        v4.4.4：記錄已成功抓到的封面來源網址至本機 kv_cache['cover_source_urls']，
        並批次推送至雲端 `_BookTracker手機精簡索引` 的「封面網址」欄（不更動主表 24 欄！），
        讓手機端首次讀取即自動快取零流量顯示。
        """
        clean_items: List[Dict[str, Any]] = []
        seen_k: set = set()
        for it in (entries or []):
            if not isinstance(it, dict):
                continue
            cu = sanitize_melonbooks_cover_url(str(it.get("cover_url") or it.get("image_url") or "").strip())
            if not cu or not cu.startswith(("http://", "https://")) or is_placeholder_cover(cu):
                continue
            rid = str(it.get("record_id") or "").strip()
            bk = str(it.get("book_key") or "").strip()
            isbn_v = normalize_isbn(str(it.get("isbn") or ""))
            title_v = str(it.get("title") or "").strip()
            ckey = str(it.get("cover_key") or "").strip() or cover_key_for_book(isbn=isbn_v, book_key=bk, title=title_v, record_id=rid)
            sig = rid or ckey or bk or title_v
            if not sig or sig in seen_k:
                continue
            seen_k.add(sig)
            clean_items.append({
                "cover_key": ckey,
                "record_id": rid,
                "book_key": bk,
                "isbn": isbn_v,
                "title": title_v,
                "cover_url": cu,
            })
        if not clean_items:
            return 0

        with cover_src_lock:
            src_map = dict(storage.get_kv("cover_source_urls") or {})
            for it in clean_items:
                if it["cover_key"]:
                    src_map[it["cover_key"]] = it["cover_url"]
                if it["record_id"]:
                    src_map[it["record_id"]] = it["cover_url"]
            storage.set_kv("cover_source_urls", src_map)
            st_cur = storage.get_kv("sheet_state")
            if isinstance(st_cur, dict):
                c_map = dict(st_cur.get("cover_urls") or {})
                for it in clean_items:
                    for key_cand in (it["record_id"], it["isbn"], it["book_key"], it["title"]):
                        if key_cand:
                            c_map[key_cand] = it["cover_url"]
                st_cur["cover_urls"] = c_map
                storage.set_kv("sheet_state", st_cur)

        def _do_push(batch_all=list(clean_items)):
            g = get_gas()
            if not g.is_configured():
                return 0
            st_now = storage.get_kv("sheet_state") or {}
            cloud_v = str(st_now.get("version") or "").strip()
            if cloud_v and not is_gas_version_exact_match(cloud_v, REQUIRED_GAS_VERSION):
                return 0
            total_upd = 0
            for i in range(0, len(batch_all), 250):
                sl = [
                    {
                        "record_id": x["record_id"],
                        "book_key": x["book_key"],
                        "isbn": x["isbn"],
                        "title": x["title"],
                        "cover_url": x["cover_url"],
                    }
                    for x in batch_all[i:i + 250]
                ]
                try:
                    r = g.update_cover_urls(sl) or {}
                    total_upd += int(r.get("updated") or 0)
                except Exception as exc:
                    logger.warn("MEDIA", "cover.cloud_push.warn", f"☁️ 推送封面網址至手機索引部分失敗：{exc}")
                    break
            if total_upd > 0:
                logger.info("MEDIA", "cover.cloud_push.done", f"☁️ 已同步 {total_upd} 張封面網址至雲端手機精簡索引（共送出 {len(batch_all)} 筆）")
            return total_upd

        if async_push:
            if get_gas().is_configured():
                sl_all = [
                    {
                        "record_id": x["record_id"],
                        "book_key": x["book_key"],
                        "isbn": x["isbn"],
                        "title": x["title"],
                        "cover_url": x["cover_url"],
                    }
                    for x in clean_items
                ]
                sync_engine.enqueue_cover_urls(sl_all, reason="cover_batch")
            return len(clean_items)
        return _do_push()

    @app.route("/api/covers/push_to_cloud", methods=["POST"])
    def api_covers_push_to_cloud():
        """
        v4.4.4：一鍵彙整本機既有封面來源（cover_source_urls、enrich_cache、doujin_works_cache、latest_fetch、BW／博客來連結公式），
        批次推送至雲端 `_BookTracker手機精簡索引` 供手機端首次讀取即自動快取顯示（不更動主表 24 欄）。
        """
        g = get_gas()
        if not g.is_configured():
            return jsonify({"ok": False, "error": "尚未設定 Google Apps Script 網址"}), 400
        state = storage.get_kv("sheet_state") or {}
        src_map = dict(storage.get_kv("cover_source_urls") or {})
        existing_cloud = dict(state.get("cover_urls") or {})
        works_cache = storage.get_kv("doujin_works_cache") or {}
        latest_fetch = storage.get_kv("latest_fetch") or {}

        # 從 enrich_cache / doujin_works_cache / latest_fetch 建索引
        by_bk_img: Dict[str, str] = {}
        by_isbn_img: Dict[str, str] = {}
        by_title_img: Dict[str, str] = {}
        by_pid_img: Dict[str, str] = {}

        try:
            with storage._conn() as con:
                for bk_row, meta_j in con.execute("SELECT book_key, metadata_json FROM enrich_cache WHERE found=1").fetchall():
                    try:
                        m = json.loads(meta_j or "{}")
                        im = sanitize_melonbooks_cover_url(str(m.get("image_url") or "").strip())
                        if im and im.startswith("http") and not is_placeholder_cover(im):
                            if bk_row:
                                by_bk_img[str(bk_row)] = im
                            mi = normalize_isbn(str(m.get("isbn") or ""))
                            if mi:
                                by_isbn_img[mi] = im
                    except Exception:
                        pass
        except Exception:
            pass

        for w in (works_cache.values() if isinstance(works_cache, dict) else []):
            if not isinstance(w, dict):
                continue
            im = sanitize_melonbooks_cover_url(str(w.get("cover_url") or "").strip())
            if not im or not im.startswith("http") or is_placeholder_cover(im):
                continue
            pid = str(w.get("product_id") or "").strip()
            st_w = str(w.get("store") or "").strip().lower()
            if pid and st_w:
                by_pid_img[f"{st_w}::{pid}"] = im
            tk = normalize_doujin_key(w.get("title") or "")
            if tk:
                by_title_img[tk] = im

        for nb in (latest_fetch.get("books") or []):
            if not isinstance(nb, dict):
                continue
            im = sanitize_melonbooks_cover_url(str(nb.get("image_url") or "").strip())
            if not im or not im.startswith("http") or is_placeholder_cover(im):
                continue
            ni = normalize_isbn(str(nb.get("isbn") or ""))
            if ni and ni not in by_isbn_img:
                by_isbn_img[ni] = im
            nbk = str(nb.get("book_key") or "").strip()
            if nbk and nbk not in by_bk_img:
                by_bk_img[nbk] = im
            ntk = normalize_doujin_key(nb.get("title") or "")
            if ntk and ntk not in by_title_img:
                by_title_img[ntk] = im

        to_push: List[Dict[str, Any]] = []
        force_all = bool((request.get_json(silent=True) or {}).get("force_all", False))
        for sec in ("purchased", "wishlist", "ebook_wishlist"):
            for r in (state.get(sec) or []):
                rid = str(r.get("系統ID") or "").strip()
                bk = str(r.get("辨識鍵") or "").strip()
                title = str(r.get("書名") or "").strip()
                isbn_v = normalize_isbn(str(r.get("ISBN") or ""))
                if not title:
                    continue
                if not force_all and any(existing_cloud.get(k) for k in (rid, isbn_v, bk, title) if k):
                    continue
                ckey = cover_key_for_book(isbn=isbn_v, book_key=bk, title=title, record_id=rid)
                url = str(r.get("連結") or "").strip()
                img = (
                    src_map.get(rid)
                    or src_map.get(ckey)
                    or by_isbn_img.get(isbn_v)
                    or by_bk_img.get(bk)
                    or by_title_img.get(normalize_doujin_key(title))
                    or ""
                )
                if not img and url:
                    st_u, pid_u = extract_product_id_from_url(url)
                    if st_u and pid_u:
                        img = by_pid_img.get(f"{st_u}::{pid_u}", "")
                if not img and url:
                    # 決定性官方封面網址公式（BOOK☆WALKER 台灣 & 博客來）
                    m_bw = re.search(r"bookwalker\.com\.tw/product/(\d+)", url, re.I)
                    if m_bw:
                        pid_bw = m_bw.group(1)
                        img = f"https://taiwan-image.bookwalker.com.tw/product/{pid_bw}/{pid_bw}_1.jpg"
                    else:
                        m_bks = re.search(r"books\.com\.tw/products/(\d{10})", url, re.I)
                        if m_bks:
                            p10 = m_bks.group(1)
                            img = f"https://www.books.com.tw/img/{p10[:3]}/{p10[3:6]}/{p10[6:8]}/{p10}.jpg"
                if img:
                    to_push.append({
                        "cover_key": ckey,
                        "record_id": rid,
                        "book_key": bk,
                        "isbn": isbn_v,
                        "title": title,
                        "cover_url": img,
                    })

        updated = _record_and_push_cover_urls(to_push, async_push=False)
        return jsonify({
            "ok": True,
            "candidates": len(to_push),
            "updated": updated,
            "message": f"☁️ 已將 {updated} 張封面網址同步至雲端手機精簡索引（共彙整 {len(to_push)} 筆來源）！",
        })

    @app.route("/api/covers/search", methods=["POST"])
    def api_cover_search():
        """
        v4.1.1：三層智慧搜圖（① 下方「商品連結」主圖置頂 → ② 自訂搜圖關鍵字 OR 最新 ISBN 精準搜 → ③ 書名補搜），
        徹底修正先前書名蓋過新 ISBN 且忽略商品連結的問題，並支援使用者原地輸入精簡關鍵字試搜。
        """
        data = request.get_json(silent=True) or {}
        custom_q = str(data.get("custom_query") or "").strip()
        title_q = str(data.get("query") or data.get("title") or "").strip()
        isbn = normalize_isbn(str(data.get("isbn") or ""))
        product_url = str(data.get("product_url") or data.get("url") or "").strip()
        circle_q = clean_circle_name(data.get("circle") or "")

        if not (custom_q or title_q or isbn or product_url):
            return jsonify({"ok": False, "error": "請輸入搜圖關鍵字、書名、ISBN 或商品連結"}), 400

        cfg = load_config()
        d_settings = cfg.get("doujin_settings") or {}
        url_cands: List[Dict[str, Any]] = []
        primary_cands: List[Dict[str, Any]] = []
        title_cands: List[Dict[str, Any]] = []
        doujin_cands: List[Dict[str, Any]] = []

        def _fetch_product_url_cover() -> List[Dict[str, Any]]:
            if not product_url.startswith(("http://", "https://")):
                return []
            try:
                img = extract_cover_url_from_page(product_url, timeout=8)
                if img and not is_placeholder_cover(img):
                    return [{
                        "title": title_q or custom_q or "目前商品連結主圖",
                        "publisher": "",
                        "store": "🔗 目前商品連結",
                        "image_url": img,
                        "url": product_url,
                        "isbn": isbn,
                        "match_type": "product_url",
                    }]
            except Exception:
                pass
            return []

        def _fetch_primary() -> List[Dict[str, Any]]:
            if custom_q:
                cq_digits = normalize_isbn(custom_q)
                cq_isbn = cq_digits if (cq_digits and cq_digits == re.sub(r"[^0-9Xx]", "", custom_q).upper()) else ""
                res = lookup_barcode_online(custom_q, cq_isbn, cfg, compare_all=True)
                out_p = []
                for c in (res.get("candidates") or []):
                    im = str(c.get("image_url") or "").strip()
                    if not im or is_placeholder_cover(im):
                        continue
                    out_p.append({
                        "title": c.get("title") or "",
                        "publisher": c.get("publisher") or "",
                        "store": f"🔎 {c.get('store') or '書店'}",
                        "image_url": im,
                        "url": c.get("url") or "",
                        "isbn": c.get("isbn") or "",
                        "match_type": "custom",
                    })
                return out_p
            if isbn:
                # 關鍵修正：單獨以純 ISBN 傳入，確保觸發 is_isbn_query=True 精準查圖！
                res = lookup_barcode_online(isbn, isbn, cfg, compare_all=True)
                out_i = []
                for c in (res.get("candidates") or []):
                    im = str(c.get("image_url") or "").strip()
                    if not im or is_placeholder_cover(im):
                        continue
                    out_i.append({
                        "title": c.get("title") or "",
                        "publisher": c.get("publisher") or "",
                        "store": f"ISBN · {c.get('store') or '書店'}",
                        "image_url": im,
                        "url": c.get("url") or "",
                        "isbn": c.get("isbn") or isbn,
                        "match_type": "isbn",
                    })
                return out_i
            return []

        def _fetch_by_title() -> List[Dict[str, Any]]:
            if custom_q or not title_q:
                return []
            res = lookup_barcode_online(title_q, isbn, cfg, compare_all=True)
            out_t = []
            for c in (res.get("candidates") or []):
                im = str(c.get("image_url") or "").strip()
                if not im or is_placeholder_cover(im):
                    continue
                out_t.append({
                    "title": c.get("title") or "",
                    "publisher": c.get("publisher") or "",
                    "store": c.get("store") or "",
                    "image_url": im,
                    "url": c.get("url") or "",
                    "isbn": c.get("isbn") or "",
                    "match_type": "title",
                })
            return out_t

        def _fetch_doujin_circle_covers() -> List[Dict[str, Any]]:
            """v4.4.4：同人／簽名本剝除前後綴後，透過社團作品清單與哈密瓜純書名搜尋補找一般販售版封面！"""
            if not circle_q and "melonbooks" not in product_url.lower() and "toranoana" not in product_url.lower():
                return []
            q_base = custom_q or title_q
            if not q_base:
                return []
            prefs = list(d_settings.get("hidden_title_prefixes") or [])
            suffs = list(d_settings.get("hidden_title_suffixes") or [])
            core_t, _ = strip_doujin_title_affixes(q_base, prefixes=prefs, suffixes=suffs, strip_all_brackets=True)
            out_d: List[Dict[str, Any]] = []
            # 1. 先查社團主頁作品清單
            cid = ""
            if circle_q:
                ck = normalize_doujin_key(circle_q)
                for c_obj in (cfg.get("doujin_circles") or []):
                    if normalize_doujin_key(c_obj.get("circle_name")) == ck and c_obj.get("melon_circle_id"):
                        cid = str(c_obj["melon_circle_id"]).strip()
                        break
                if not cid:
                    meta = _lookup_melon_circle_meta_py(circle_q, "")
                    cid = str(meta.get("melon_circle_id") or "").strip()
            hdrs = _build_cover_request_headers("https://www.melonbooks.co.jp/", "https://www.melonbooks.co.jp/")
            hdrs["Accept"] = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
            if cid:
                try:
                    rc = requests.get(f"https://www.melonbooks.co.jp/circle/index.php?circle_id={cid}", headers=hdrs, timeout=10)
                    if rc.status_code == 200 and rc.text:
                        works = parse_melon_circle_works_html(rc.text)
                        hit = match_clean_title_to_circle_works(q_base, works, prefixes=prefs, suffixes=suffs)
                        if hit and hit.get("cover_url"):
                            out_d.append({
                                "title": hit["title"],
                                "publisher": circle_q or "Melonbooks",
                                "store": "🎨 社團作品清單一般版",
                                "image_url": hit["cover_url"],
                                "url": hit.get("url") or "",
                                "isbn": "",
                                "match_type": "doujin_circle",
                            })
                except Exception:
                    pass
            # 2. 補查哈密瓜純書名搜尋
            if core_t and len(core_t) >= 2:
                try:
                    from urllib.parse import quote
                    rs = requests.get(
                        f"https://www.melonbooks.co.jp/search/search.php?mode=search&category_id=0&text_type=title&name={quote(core_t[:36])}",
                        headers=hdrs,
                        timeout=10,
                    )
                    if rs.status_code == 200 and rs.text:
                        s_works = parse_melon_circle_works_html(rs.text)
                        hit2 = match_clean_title_to_circle_works(q_base, s_works, prefixes=prefs, suffixes=suffs)
                        if hit2 and hit2.get("cover_url"):
                            out_d.append({
                                "title": hit2["title"],
                                "publisher": circle_q or "Melonbooks",
                                "store": "🍈 哈密瓜一般版搜尋",
                                "image_url": hit2["cover_url"],
                                "url": hit2.get("url") or "",
                                "isbn": "",
                                "match_type": "doujin_search",
                            })
                except Exception:
                    pass
            return out_d

        with ThreadPoolExecutor(max_workers=4) as pool:
            f_url = pool.submit(_fetch_product_url_cover)
            f_pri = pool.submit(_fetch_primary)
            f_tit = pool.submit(_fetch_by_title)
            f_dj = pool.submit(_fetch_doujin_circle_covers)
            try:
                url_cands = f_url.result()
            except Exception:
                url_cands = []
            try:
                primary_cands = f_pri.result()
            except Exception:
                primary_cands = []
            try:
                title_cands = f_tit.result()
            except Exception:
                title_cands = []
            try:
                doujin_cands = f_dj.result()
            except Exception:
                doujin_cands = []

        seen_img = set()
        out = []
        for bucket in (url_cands, doujin_cands, primary_cands, title_cands):
            for item in bucket:
                im = item["image_url"]
                if im in seen_img:
                    continue
                seen_img.add(im)
                out.append(item)

        return jsonify({
            "ok": True,
            "candidates": out[:20],
            "used_mode": "custom" if custom_q else "auto",
            "used_query": custom_q or (isbn or title_q),
            "used_product_url": bool(url_cands),
            "used_isbn": bool(isbn and not custom_q),
        })

    # ==================== v4.4.6 瀏覽器伴侶擴充套件位置管理・一鍵安全覆蓋・防呆版本提醒 ====================
    def _get_bundled_extension_dir() -> Path:
        for base in (get_app_root(), get_bundle_root()):
            cand = base / "browser_extension"
            if (cand / "manifest.json").exists():
                return cand
        return get_app_root() / "browser_extension"

    def _read_ext_manifest_info(ext_dir: Path) -> Tuple[str, str]:
        m_path = ext_dir / "manifest.json"
        if not m_path.exists():
            return "", ""
        try:
            obj = json.loads(m_path.read_text(encoding="utf-8"))
            return str(obj.get("version") or "").strip(), str(obj.get("name") or "").strip()
        except Exception:
            return "", ""

    def _build_extension_status_dict() -> Dict[str, Any]:
        cfg = load_config()
        bundled_dir = _get_bundled_extension_dir()
        bundled_ver, _ = _read_ext_manifest_info(bundled_dir)
        bundled_ver = bundled_ver or APP_VERSION
        configured_raw = str(cfg.get("extension_install_dir") or "").strip()
        target_dir = Path(configured_raw) if configured_raw else bundled_dir
        try:
            is_custom_dir = bool(configured_raw) and (target_dir.resolve() != bundled_dir.resolve())
        except Exception:
            is_custom_dir = bool(configured_raw) and (str(target_dir).lower() != str(bundled_dir).lower())

        target_exists = target_dir.exists() and target_dir.is_dir()
        target_ver, target_name = _read_ext_manifest_info(target_dir) if target_exists else ("", "")
        running_ver = str(_last_ext_seen_cache.get("version") or "").strip()
        running_seen_at = str(_last_ext_seen_cache.get("seen_at") or "").strip()
        is_legacy_running = (running_ver == "legacy_4.4.5")

        needs_copy_update = False
        if is_custom_dir:
            if not target_ver:
                needs_copy_update = True
            elif _parse_semver_tuple(target_ver) < _parse_semver_tuple(bundled_ver):
                needs_copy_update = True

        needs_browser_reload = is_legacy_running or (
            bool(running_ver) and (_parse_semver_tuple(running_ver) < _parse_semver_tuple(bundled_ver))
        )
        browser_verified = bool(running_ver) and (not is_legacy_running) and (not needs_browser_reload)

        if needs_copy_update:
            alert_level = "copy"
            alert_msg = (
                f"⚠️ 目標資料夾磁碟檔案為 {('v' + target_ver) if target_ver else '尚未安裝'}（主程式最新隨附 v{bundled_ver}），"
                f"請先點「📥 一鍵覆蓋更新套件檔案」，再到瀏覽器按 ↻ 重新載入！"
            )
        elif needs_browser_reload:
            alert_level = "reload"
            old_lbl = "舊版（≤ v4.4.5）" if is_legacy_running else f"舊版 v{running_ver}"
            alert_msg = (
                f"⛔ 磁碟檔案已為最新 v{bundled_ver}，但偵測到瀏覽器目前仍在執行{old_lbl} —— "
                f"請至 chrome://extensions/ 或 edge://extensions/ 對 BookTracker 套件點「↻ 重新載入」（重載後會自動報到並轉綠燈）！"
            )
        elif not browser_verified:
            alert_level = "unverified"
            alert_msg = (
                f"🟡 磁碟資料夾檔案已為最新 v{bundled_ver}，但「尚未收到瀏覽器回報實際執行版號」—— "
                f"請到瀏覽器擴充功能頁對 BookTracker 套件按一下「↻ 重新載入」，瀏覽器會立刻自動報到確認！"
            )
        else:
            alert_level = "ok"
            alert_msg = f"✅ 磁碟檔案與瀏覽器實際執行版本皆已確認為最新 v{bundled_ver}（最近報到：{running_seen_at}）"

        return {
            "bundled_dir": str(bundled_dir),
            "bundled_version": bundled_ver,
            "configured_dir": configured_raw,
            "target_dir": str(target_dir),
            "is_custom_dir": is_custom_dir,
            "target_exists": target_exists,
            "target_manifest_version": target_ver,
            "target_manifest_name": target_name,
            "running_version": running_ver,
            "running_seen_at": running_seen_at,
            "is_legacy_running": is_legacy_running,
            "browser_verified": browser_verified,
            "needs_copy_update": needs_copy_update,
            "needs_browser_reload": needs_browser_reload,
            "alert_level": alert_level,
            "alert_message": alert_msg,
        }

    @app.route("/api/extension/status", methods=["GET"])
    def api_extension_status():
        return jsonify({"ok": True, **_build_extension_status_dict()})

    @app.route("/api/extension/deploy", methods=["POST"])
    def api_extension_deploy():
        """v4.4.6：一鍵將隨附新版 browser_extension/ 安全複製覆蓋至使用者指定的瀏覽器套件資料夾（具嚴格防呆驗證）。"""
        data = request.get_json(silent=True) or {}
        raw_target = str(data.get("target_dir") if "target_dir" in data else (load_config().get("extension_install_dir") or "")).strip()
        bundled_dir = _get_bundled_extension_dir()
        bundled_ver, _ = _read_ext_manifest_info(bundled_dir)
        bundled_ver = bundled_ver or APP_VERSION
        if not (bundled_dir / "manifest.json").exists():
            return jsonify({"ok": False, "error": f"找不到主程式隨附的套件來源資料夾：{bundled_dir}"}), 404

        if not raw_target:
            save_config({"extension_install_dir": ""})
            st_now = _build_extension_status_dict()
            return jsonify({
                "ok": True,
                "already_bundled": True,
                "copied": 0,
                "version": bundled_ver,
                "message": f"✅ 目前直接使用程式內建目錄（{bundled_dir}），檔案已是最新 v{bundled_ver}，直接到瀏覽器擴充功能頁點 ↻ 重新載入即可！",
                "status": st_now,
            })

        target_dir = Path(raw_target).expanduser()
        try:
            if target_dir.resolve() == bundled_dir.resolve():
                save_config({"extension_install_dir": str(target_dir)})
                st_now = _build_extension_status_dict()
                return jsonify({
                    "ok": True,
                    "already_bundled": True,
                    "copied": 0,
                    "version": bundled_ver,
                    "message": f"✅ 指定路徑與程式內建目錄相同，檔案已是最新 v{bundled_ver}，直接到瀏覽器擴充功能頁點 ↻ 重新載入即可！",
                    "status": st_now,
                })
        except Exception:
            pass

        # 安全防呆 1：禁止指定磁碟根目錄或系統核心目錄
        norm_low = str(target_dir).replace("/", "\\").rstrip("\\").lower()
        if len(norm_low) <= 3 or any(
            norm_low == bad or norm_low.endswith(bad)
            for bad in ("c:", "d:", "e:", "c:\\windows", "c:\\program files", "c:\\program files (x86)", "c:\\users")
        ):
            return jsonify({
                "ok": False,
                "error": "🛡️ 安全防呆攔截：請勿選擇磁碟根目錄或系統目錄，請指定專屬的套件資料夾（例如 D:\\BookTracker_Ext）。",
            }), 400

        # 安全防呆 2：若目標目錄已存在且非空，必須是原本就含有 BookTracker manifest.json 的套件目錄，嚴防誤蓋桌面或個人檔案！
        if target_dir.exists():
            if not target_dir.is_dir():
                return jsonify({"ok": False, "error": "指定的路徑是一個檔案而非資料夾，請選擇資料夾路徑。"}), 400
            existing_items = [p for p in target_dir.iterdir() if p.name not in ("desktop.ini", "Thumbs.db", ".DS_Store")]
            if existing_items:
                t_ver, t_name = _read_ext_manifest_info(target_dir)
                if not t_ver or "booktracker" not in t_name.lower():
                    return jsonify({
                        "ok": False,
                        "error": (
                            "🛡️ 安全防呆攔截：目標資料夾內已有其他檔案，且未偵測到 BookTracker 擴充套件的 manifest.json！"
                            "為避免誤覆蓋您的個人資料，已取消操作。請改選原本載入的 BookTracker 套件資料夾，或新建一個專屬空資料夾。"
                        ),
                    }), 400

        # 執行安全複製（僅複製套件檔案，排除 __pycache__ / .pyc）
        target_dir.mkdir(parents=True, exist_ok=True)
        allowed_exts = {".json", ".js", ".html", ".css", ".md", ".png", ".svg", ".ico", ".txt"}
        copied_files = 0
        for src_p in bundled_dir.rglob("*"):
            if src_p.is_dir():
                continue
            rel = src_p.relative_to(bundled_dir)
            if "__pycache__" in rel.parts or src_p.suffix.lower() not in allowed_exts:
                continue
            dst_p = target_dir / rel
            dst_p.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_p, dst_p)
            copied_files += 1

        save_config({"extension_install_dir": str(target_dir)})
        # 剛覆蓋完磁碟檔案，清空先前的瀏覽器報到快取，強制等待瀏覽器按 ↻ 重新載入報到確認！
        _last_ext_seen_cache.clear()
        try:
            storage.set_kv("last_seen_extension", {})
        except Exception:
            pass
        st_now = _build_extension_status_dict()
        msg = f"✅ 已安全覆蓋更新 {copied_files} 個套件檔案（v{bundled_ver}）至 {target_dir}！請到瀏覽器擴充功能頁點 ↻ 重新載入即可。"
        logger.success("EXTENSION", "extension.deploy.done", msg)
        return jsonify({
            "ok": True,
            "already_bundled": False,
            "copied": copied_files,
            "version": bundled_ver,
            "target_dir": str(target_dir),
            "message": msg,
            "status": st_now,
        })

    @app.route("/api/extension/browse_dir", methods=["POST"])
    def api_extension_browse_dir():
        """開啟 Windows 原生選取資料夾對話框，讓使用者免手動貼路徑。"""
        if sys.platform != "win32":
            return jsonify({"ok": False, "error": "原生資料夾選取僅支援 Windows，請直接貼上路徑"}), 400
        try:
            ps_script = (
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$f = New-Object System.Windows.Forms.FolderBrowserDialog; "
                "$f.Description = '請選擇 Chrome / Edge 載入的 BookTracker 伴侶擴充套件資料夾（或新建空資料夾）'; "
                "$f.ShowNewFolderButton = $true; "
                "if ($f.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $f.SelectedPath }"
            )
            res = subprocess.run(
                ["powershell", "-NoProfile", "-STA", "-Command", ps_script],
                capture_output=True,
                text=True,
                timeout=120,
            )
            chosen = (res.stdout or "").strip().splitlines()
            path_out = chosen[-1].strip() if chosen else ""
            if not path_out:
                return jsonify({"ok": True, "canceled": True, "path": ""})
            return jsonify({"ok": True, "canceled": False, "path": path_out})
        except Exception as exc:
            return jsonify({"ok": False, "error": f"無法開啟選取資料夾視窗（請改用手動貼上路徑）：{exc}"}), 500

    @app.route("/api/extension/open_dir", methods=["POST"])
    def api_extension_open_dir():
        data = request.get_json(silent=True) or {}
        raw_t = str(data.get("target_dir") or (load_config().get("extension_install_dir") or "")).strip()
        target_dir = Path(raw_t) if raw_t else _get_bundled_extension_dir()
        if not target_dir.exists():
            return jsonify({"ok": False, "error": f"資料夾尚不存在：{target_dir}"}), 404
        try:
            if sys.platform == "win32":
                os.startfile(str(target_dir))  # type: ignore[attr-defined]
            return jsonify({"ok": True, "path": str(target_dir)})
        except Exception as exc:
            return jsonify({"ok": False, "error": f"無法開啟資料夾：{exc}"}), 500

    # ==================== v4.1.0 同人社團 ↔ 作者管理・簽名本提醒・Chrome/Edge 擴充套件 API ====================
    # v4.14.0：統一交由 CloudWriteGateway (sync_engine) 單一寫入 Worker 排程回寫，徹底杜絕多執行緒互搶 GAS DocumentLock
    def _push_doujin_circles_to_sheet_now(
        *,
        reason: str = "",
        also_backup_rules: bool = True,
        log_success: bool = True,
    ) -> Tuple[bool, str]:
        """立即經由單一雲端寫入閘道將 doujin_circles 寫回 Google 試算表公開分頁「同人社團」。"""
        sync_engine.enqueue_snapshot(
            channel="doujin_circles",
            priority=1,
            coalesce_key="doujin_circles_latest",
            immediate=False,
            delay_sec=30.0,
            reason=reason or "同步同人社團",
        )
        ok, err = sync_engine.flush_channel_now("doujin_circles")
        if ok and also_backup_rules:
            sync_engine.enqueue_snapshot(
                channel="settings_backup",
                priority=3,
                coalesce_key="settings_backup_latest",
                delay_sec=5.0,
                immediate=False,
                reason=reason or "備份規則快照",
            )
        return ok, err

    def _schedule_doujin_circles_sheet_sync(
        *,
        immediate: bool = False,
        delay_sec: float = 20.0,
        reason: str = "",
        also_backup_rules: bool = True,
    ) -> None:
        """透過 CloudWriteGateway 排程（或立即背景）將 doujin_circles 回寫試算表「同人社團」分頁。"""
        sync_engine.enqueue_snapshot(
            channel="doujin_circles",
            priority=(1 if immediate else 3),
            coalesce_key="doujin_circles_latest",
            delay_sec=delay_sec,
            immediate=immediate,
            reason=reason or "自動防抖回寫",
        )
        if also_backup_rules:
            sync_engine.enqueue_snapshot(
                channel="settings_backup",
                priority=3,
                coalesce_key="settings_backup_latest",
                delay_sec=max(5.0, float(delay_sec)),
                immediate=False,
                reason=reason or "備份規則快照",
            )

    def _flush_pending_doujin_circles_sync(wait: bool = False) -> bool:
        """若 CloudWriteGateway 尚有待回寫的社團快照，立即沖刷推上試算表「同人社團」分頁。"""
        counts = sync_engine.get_channel_counts()
        if not counts.get("doujin_circles"):
            return False
        if wait:
            ok, _ = sync_engine.flush_channel_now("doujin_circles")
            return ok
        _schedule_doujin_circles_sheet_sync(immediate=True, reason="批次作業結束自動沖刷", also_backup_rules=False)
        return True

    @app.route("/api/doujin/ping", methods=["GET"])
    def api_doujin_ping():
        cfg = load_config()
        ext_st = _build_extension_status_dict()
        return jsonify({
            "ok": True,
            "app_version": APP_VERSION,
            "required_gas_version": REQUIRED_GAS_VERSION,
            "required_extension_version": ext_st.get("bundled_version") or "",
            "doujin_settings": cfg.get("doujin_settings") or {},
            "circles_count": len(cfg.get("doujin_circles") or []),
            "extension_status": ext_st,
        })

    @app.route("/api/doujin/overview", methods=["GET"])
    def api_doujin_overview():
        cfg = load_config()
        state = storage.get_kv("sheet_state") or {}
        works_cache = storage.get_kv("doujin_works_cache") or {}
        cat = build_doujin_catalog(
            state,
            circles_cfg=cfg.get("doujin_circles") or [],
            works_cache=works_cache,
            doujin_settings=cfg.get("doujin_settings") or {},
            commercial_overrides=cfg.get("commercial_imprint_overrides") or [],
        )
        stored_alerts = storage.get_kv("doujin_new_releases") or []
        dismissed = storage.get_kv("doujin_new_releases_dismissed") or []
        active_releases = filter_active_doujin_new_releases(stored_alerts, state, dismissed)
        store_auth = storage.get_kv("doujin_store_auth") or {}
        return jsonify({
            "ok": True,
            **cat,
            "doujin_settings": cfg.get("doujin_settings") or {},
            "affix_candidates": detect_doujin_title_affix_candidates(state),
            "new_releases": active_releases,
            "extension_status": _build_extension_status_dict(),
            "store_auth": store_auth,
            "extension_dir": str(get_app_root() / "browser_extension"),
        })

    @app.route("/api/doujin/circles", methods=["POST"])
    def api_doujin_circles():
        data = request.get_json(force=True) or {}
        action = str(data.get("action") or "upsert").strip().lower()
        cfg = load_config()
        cur = list(cfg.get("doujin_circles") or [])

        def _bg_sync_circles_sheet(circles_payload: List[Dict[str, Any]], snap_cfg: Dict[str, Any]) -> None:
            _push_doujin_circles_to_sheet_now(reason="社團設定異動", also_backup_rules=True, log_success=False)

        if action == "delete":
            cid = str(data.get("id") or "").strip()
            cname = str(data.get("circle_name") or "").strip()
            nxt = [x for x in cur if not ((cid and x.get("id") == cid) or (cname and x.get("circle_name") == cname))]
            saved = save_config({"doujin_circles": nxt})
            _schedule_doujin_circles_sheet_sync(immediate=True, reason=f"移除社團 {cname or cid}")
            logger.info("DOUJIN", "doujin.circle.delete", f"已移除同人社團設定：{cname or cid}")
            return jsonify({"ok": True, "doujin_circles": saved.get("doujin_circles") or []})

        if action == "toggle_watch":
            cid = str(data.get("id") or "").strip()
            enabled = bool(data.get("watch_signature", True))
            for x in cur:
                if x.get("id") == cid:
                    x["watch_signature"] = enabled
                    break
            saved = save_config({"doujin_circles": cur})
            _schedule_doujin_circles_sheet_sync(immediate=True, reason="切換簽名提醒")
            return jsonify({"ok": True, "doujin_circles": saved.get("doujin_circles") or []})

        if action == "toggle_notify":
            cid = str(data.get("id") or "").strip()
            cname = str(data.get("circle_name") or "").strip()
            enabled = bool(data.get("notify_new_releases", False))
            found = False
            for x in cur:
                if (cid and x.get("id") == cid) or (cname and normalize_doujin_key(x.get("circle_name")) == normalize_doujin_key(cname)):
                    x["notify_new_releases"] = enabled
                    found = True
                    break
            if not found and cname:
                new_c = sanitize_circle_entry({
                    "circle_name": cname,
                    "authors": data.get("authors") or [],
                    "melon_circle_id": data.get("melon_circle_id") or "",
                    "tora_circle_id": data.get("tora_circle_id") or "",
                    "notify_new_releases": enabled,
                })
                if new_c:
                    cur.append(new_c)
            saved = save_config({"doujin_circles": cur})
            if bool(data.get("sync_sheet_now", False)):
                sheet_ok, sheet_err = _push_doujin_circles_to_sheet_now(reason=f"切換新刊通知 {cname or cid}", also_backup_rules=False, log_success=False)
                logger.info("DOUJIN", "doujin.circle.toggle_notify", f"{'🔔 已開啟' if enabled else '🔕 已關閉'}社團新刊背景通知：{cname or cid}{'（已同步試算表）' if sheet_ok else ''}")
                return jsonify({"ok": True, "sheet_synced": sheet_ok, "sheet_sync_error": sheet_err, "doujin_circles": saved.get("doujin_circles") or []})
            _schedule_doujin_circles_sheet_sync(immediate=True, reason=f"切換新刊通知 {cname or cid}")
            logger.info("DOUJIN", "doujin.circle.toggle_notify", f"{'🔔 已開啟' if enabled else '🔕 已關閉'}社團新刊背景通知：{cname or cid}")
            return jsonify({"ok": True, "doujin_circles": saved.get("doujin_circles") or []})

        if action == "batch_notify":
            enabled = bool(data.get("notify_new_releases", False))
            target_ids = set(str(x).strip() for x in (data.get("ids") or []) if str(x).strip())
            changed_cnt = 0
            for x in cur:
                if not target_ids or x.get("id") in target_ids:
                    if bool(x.get("notify_new_releases", False)) != enabled:
                        x["notify_new_releases"] = enabled
                        changed_cnt += 1
            saved = save_config({"doujin_circles": cur})
            _schedule_doujin_circles_sheet_sync(immediate=True, reason="批次切換新刊通知")
            logger.success("DOUJIN", "doujin.circle.batch_notify", f"批次{'開啟' if enabled else '關閉'} {changed_cnt} 個社團的新刊背景偵測")
            return jsonify({"ok": True, "changed": changed_cnt, "doujin_circles": saved.get("doujin_circles") or []})

        incoming = data.get("circles") if isinstance(data.get("circles"), list) else [data]
        is_manual_edit = bool(data.get("manual_edit", False)) or action == "edit"
        sync_sheet_now = is_manual_edit or bool(data.get("sync_sheet_now", False))
        async_sync = bool(data.get("async_sync", False))
        merged, added, updated = merge_doujin_circle_records(
            cur,
            incoming,
            prefer_incoming_flags=("notify_new_releases" in data),
            replace_fields=is_manual_edit,
        )
        saved = save_config({"doujin_circles": merged})
        sheet_synced = False
        sheet_sync_error = ""
        queued_for_sync = False
        if sync_sheet_now and not async_sync:
            sheet_synced, sheet_sync_error = _push_doujin_circles_to_sheet_now(
                reason=("手動編輯社團" if is_manual_edit else "擴充套件手動收錄社團"),
                also_backup_rules=True,
                log_success=False,
            )
        else:
            _schedule_doujin_circles_sheet_sync(
                immediate=True,
                reason=("擴充套件即時入列社團" if async_sync else "更新社團對應表"),
                also_backup_rules=True,
            )
            queued_for_sync = True
        logger.success("DOUJIN", "doujin.circle.upsert", f"同人社團對應表已更新（新增 {added}・更新 {updated}・共 {len(merged)} 個社團{'・已同步試算表' if sheet_synced else ('・已排隊背景同步' if queued_for_sync else '')}）")
        return jsonify({
            "ok": True,
            "added": added,
            "updated": updated,
            "total_circles": len(merged),
            "sheet_synced": sheet_synced,
            "queued_for_sync": queued_for_sync,
            "sheet_sync_error": sheet_sync_error,
            "sync_status": sync_engine.get_status(),
            "doujin_circles": saved.get("doujin_circles") or [],
        })

    @app.route("/api/doujin/settings", methods=["POST"])
    def api_doujin_settings():
        data = request.get_json(force=True) or {}
        cfg = load_config()
        cur = dict(cfg.get("doujin_settings") or {})
        if "notify_any_owned_circle_author" in data:
            cur["notify_any_owned_circle_author"] = bool(data["notify_any_owned_circle_author"])
        if "notify_new_releases_discord" in data:
            cur["notify_new_releases_discord"] = bool(data["notify_new_releases_discord"])
        if "new_release_window_days" in data:
            try:
                cur["new_release_window_days"] = max(1, min(365, int(data["new_release_window_days"] or 60)))
            except Exception:
                cur["new_release_window_days"] = 60
        if "new_release_include_upcoming" in data:
            cur["new_release_include_upcoming"] = bool(data["new_release_include_upcoming"])
        if "bg_crawl_interval_days" in data:
            try:
                cur["bg_crawl_interval_days"] = max(1, min(30, int(data["bg_crawl_interval_days"] or 1)))
            except Exception:
                cur["bg_crawl_interval_days"] = 1
        if "keepalive_enabled" in data:
            cur["keepalive_enabled"] = bool(data["keepalive_enabled"])
        if "bg_crawl_enabled" in data:
            cur["bg_crawl_enabled"] = bool(data["bg_crawl_enabled"])
        if "bg_crawl_interval_sec" in data:
            cur["bg_crawl_interval_sec"] = max(30, min(600, int(data["bg_crawl_interval_sec"] or 90)))
        if "bg_crawl_idle_sec" in data:
            cur["bg_crawl_idle_sec"] = max(60, min(3600, int(data["bg_crawl_idle_sec"] or 300)))
        if "hide_title_affixes_enabled" in data:
            cur["hide_title_affixes_enabled"] = bool(data["hide_title_affixes_enabled"])
        for list_k in ("hidden_title_prefixes", "hidden_title_suffixes"):
            if list_k in data and isinstance(data[list_k], list):
                cleaned_l: List[str] = []
                seen_l: set = set()
                for x in data[list_k]:
                    s_x = str(x or "").strip()
                    if s_x and s_x.lower() not in seen_l:
                        seen_l.add(s_x.lower())
                        cleaned_l.append(s_x)
                cur[list_k] = cleaned_l[:80]
        saved = save_config({"doujin_settings": cur})
        # 透過統一雲端寫入閘道同步不含密鑰的個人規則快照，讓手機端自動同步最新前後綴隱藏規則
        sync_engine.enqueue_snapshot(
            channel="settings_backup",
            priority=3,
            coalesce_key="settings_backup_latest",
            delay_sec=3.0,
            immediate=False,
            reason="更新同人設定",
        )
        logger.success(
            "DOUJIN",
            "doujin.settings.save",
            f"已更新同人設定（任一本提醒：{cur.get('notify_any_owned_circle_author')}・前後綴隱藏：{cur.get('hide_title_affixes_enabled')} / {len(cur.get('hidden_title_prefixes') or [])}前+{len(cur.get('hidden_title_suffixes') or [])}後・背景慢爬：{cur.get('bg_crawl_enabled')}）",
        )
        return jsonify({"ok": True, "doujin_settings": saved.get("doujin_settings") or cur})

    @app.route("/api/doujin/match", methods=["POST"])
    def api_doujin_match():
        """供 Chrome/Edge 本機擴充套件在哈密瓜／虎之穴頁面即時查詢（v5.0.2 走雙層 MemoryIndex 常駐快取，支援單批 150 本 < 30ms！）。"""
        data = request.get_json(force=True) or {}
        cfg = load_config()
        state = storage.get_kv("sheet_state") or {}
        circles = cfg.get("doujin_circles") or []
        d_settings = cfg.get("doujin_settings") or {}
        mem = get_memory_index()
        sheet_idx = mem.get_doujin_sheet_index(
            storage._resolved_key,
            state,
            _collect_sheet_doujin_index,
        )
        from core.db.repositories.collection_repo import CollectionRepository as _CRepoM
        col_idx = mem.get_data_slot(
            storage._resolved_key,
            "collection_match_idx",
            lambda: _CRepoM().build_fast_match_index(),
        )
        if isinstance(data.get("items"), list):
            results = [
                match_doujin_item(
                    it,
                    state,
                    circles,
                    d_settings,
                    precomputed_index=sheet_idx,
                    precomputed_collection_index=col_idx,
                )
                for it in data["items"][:150]
            ]
            return jsonify({"ok": True, "results": results})
        res = match_doujin_item(
            data,
            state,
            circles,
            d_settings,
            precomputed_index=sheet_idx,
            precomputed_collection_index=col_idx,
        )
        return jsonify(res)

    @app.route("/api/doujin/works/ingest", methods=["POST"])
    def api_doujin_works_ingest():
        """接收擴充套件在社團頁／商品頁／關注名單／背景慢爬收集到的社團、繪師與作品目錄，並偵測已收社團新刊。"""
        data = request.get_json(force=True) or {}
        cfg = load_config()
        in_circles = data.get("circles") if isinstance(data.get("circles"), list) else []
        in_works = data.get("works") if isinstance(data.get("works"), list) else []
        added_c = 0
        updated_c = 0
        circles_now = list(cfg.get("doujin_circles") or [])
        comm_ov = list(cfg.get("commercial_imprint_overrides") or [])
        sheet_synced = False
        sheet_sync_error = ""
        queued_for_sync = False
        sync_sheet_now = bool(data.get("sync_sheet_now", False))
        async_sync = bool(data.get("async_sync", False))
        if in_circles:
            valid_in_circles = [
                c for c in in_circles
                if isinstance(c, dict) and not is_commercial_imprint_name(c.get("circle_name") or c.get("name") or "", comm_ov)
            ]
            if valid_in_circles:
                merged_c, added_c, updated_c = merge_doujin_circle_records(circles_now, valid_in_circles)
                save_config({"doujin_circles": merged_c})
                circles_now = merged_c
                if sync_sheet_now and not async_sync:
                    sheet_synced, sheet_sync_error = _push_doujin_circles_to_sheet_now(
                        reason="擴充套件手動／批次收錄社團",
                        also_backup_rules=True,
                        log_success=True,
                    )
                elif sync_sheet_now and async_sync:
                    _schedule_doujin_circles_sheet_sync(
                        immediate=True,
                        reason="擴充套件非阻塞批次收錄社團",
                        also_backup_rules=True,
                    )
                    queued_for_sync = True
                elif added_c > 0 or updated_c > 0:
                    _schedule_doujin_circles_sheet_sync(
                        immediate=False,
                        delay_sec=20.0,
                        reason="逛頁自動收錄社團",
                    )
                    queued_for_sync = True
        added_w = 0
        new_alerts: List[Dict[str, Any]] = []
        if in_works:
            cur_w = storage.get_kv("doujin_works_cache") or {}
            state = storage.get_kv("sheet_state") or {}
            baseline = storage.get_kv("doujin_baseline_circles") or []
            d_set = cfg.get("doujin_settings") or {}
            ingest_source = str(data.get("source") or "manual_browse").strip().lower()
            new_alerts, next_baseline = detect_circle_new_releases(
                cur_w,
                in_works,
                state,
                circles_cfg=circles_now,
                baseline_circles=baseline,
                source=ingest_source,
                window_days=int(d_set.get("new_release_window_days") or 60),
                include_upcoming=bool(d_set.get("new_release_include_upcoming", True)),
            )
            storage.set_kv("doujin_baseline_circles", next_baseline)
            next_w, added_w = merge_doujin_works_cache(cur_w, in_works)
            storage.set_kv("doujin_works_cache", next_w)

            if new_alerts:
                stored_alerts = list(storage.get_kv("doujin_new_releases") or [])
                existing_ak = {str(x.get("key") or "") for x in stored_alerts}
                fresh_push = [a for a in new_alerts if a["key"] not in existing_ak]
                if fresh_push:
                    stored_alerts = (fresh_push + stored_alerts)[:100]
                    storage.set_kv("doujin_new_releases", stored_alerts)
                    logger.success(
                        "DOUJIN",
                        "doujin.new_release.found",
                        f"🆕 偵測到 {len(fresh_push)} 本已收社團同人新刊：{'、'.join(a['title'] for a in fresh_push[:3])}",
                    )
                    if bool((cfg.get("doujin_settings") or {}).get("notify_new_releases_discord", False)):
                        lines = [
                            f"・**[{a.get('circle_name') or a.get('store')}]** [{a['title']}]({a.get('url') or ''})"
                            for a in fresh_push[:6]
                        ]
                        dispatch_notification(
                            cfg,
                            f"🎨 BookTracker 發現 {len(fresh_push)} 本已收社團同人新刊！",
                            "\n".join(lines),
                            color=0xEC4899,
                        )
        if added_c or updated_c or added_w:
            logger.info("DOUJIN", "doujin.ingest", f"擴充套件同步同人資料：社團 +{added_c}/更新 {updated_c}、作品目錄 +{added_w}")
        return jsonify({
            "ok": True,
            "circles_added": added_c,
            "circles_updated": updated_c,
            "total_circles": len(circles_now),
            "sheet_synced": sheet_synced,
            "queued_for_sync": queued_for_sync,
            "sheet_sync_error": sheet_sync_error,
            "sync_status": sync_engine.get_status(),
            "works_added": added_w,
            "new_releases_count": len(new_alerts),
            "new_releases": new_alerts[:20],
        })

    @app.route("/api/doujin/new_releases/dismiss", methods=["POST"])
    def api_doujin_new_releases_dismiss():
        """將單筆或全部同人社團新刊提醒標記為已看過。"""
        data = request.get_json(force=True) or {}
        key = str(data.get("key") or "").strip()
        dismiss_all = bool(data.get("all", False))
        dismissed = list(storage.get_kv("doujin_new_releases_dismissed") or [])
        stored = list(storage.get_kv("doujin_new_releases") or [])
        if dismiss_all:
            for a in stored:
                k = str(a.get("key") or "").strip()
                if k and k not in dismissed:
                    dismissed.append(k)
            storage.set_kv("doujin_new_releases_dismissed", dismissed[-500:])
            storage.set_kv("doujin_new_releases", [])
            return jsonify({"ok": True, "remaining": 0})
        if key:
            if key not in dismissed:
                dismissed.append(key)
                storage.set_kv("doujin_new_releases_dismissed", dismissed[-500:])
            stored = [a for a in stored if str(a.get("key") or "") != key]
            storage.set_kv("doujin_new_releases", stored)
        return jsonify({"ok": True, "remaining": len(stored)})

    @app.route("/api/doujin/auth_status", methods=["GET", "POST"])
    def api_doujin_auth_status():
        """v4.2.0：記錄與查詢哈密瓜／虎之穴登入與 R18 狀態（絕不儲存帳密，過期時自動暫停慢爬並可選通知）。"""
        cur = dict(storage.get_kv("doujin_store_auth") or {})
        if request.method == "GET":
            return jsonify({"ok": True, "store_auth": cur})
        data = request.get_json(force=True) or {}
        store = str(data.get("store") or "").strip().lower()
        if store not in ("melonbooks", "toranoana"):
            return jsonify({"ok": False, "error": "store 必須為 melonbooks 或 toranoana"}), 400
        prev = cur.get(store) or {}
        logged_in = bool(data.get("logged_in", False))
        r18_ok = bool(data.get("r18_ok", False))
        now_s = datetime.now().strftime("%Y-%m-%d %H:%M")
        entry = {
            "store": store,
            "logged_in": logged_in,
            "r18_ok": r18_ok,
            "reason": str(data.get("reason") or "").strip(),
            "checked_at": now_s,
            "last_alert_date": str(prev.get("last_alert_date") or ""),
        }
        today_s = datetime.now().strftime("%Y-%m-%d")
        if (not logged_in) and entry["last_alert_date"] != today_s:
            cfg = load_config()
            sname = "哈密瓜書店（Melonbooks）" if store == "melonbooks" else "虎之穴（Toranoana）"
            login_url = "https://www.melonbooks.co.jp/mypage/login.php" if store == "melonbooks" else "https://ec.toranoana.jp/tora_r/ec/mypage/"
            logger.warn("DOUJIN", f"doujin.auth.expired.{store}", f"⚠️ 偵測到 {sname} 登入已過期，背景社團慢爬已自動暫停（請手動重登）")
            if bool((cfg.get("doujin_settings") or {}).get("notify_new_releases_discord", False)):
                dispatch_notification(
                    cfg,
                    f"⚠️ {sname} 登入狀態已過期",
                    f"擴充套件已自動暫停該店背景社團巡檢（絕不硬撞風控）。\n請開啟瀏覽器手動重新登入：{login_url}",
                    color=0xF59E0B,
                )
            entry["last_alert_date"] = today_s
        cur[store] = entry
        storage.set_kv("doujin_store_auth", cur)
        return jsonify({"ok": True, "store_auth": cur})

    @app.route("/api/doujin/import_orders", methods=["POST"])
    def api_doujin_import_orders():
        """
        接收擴充套件從「通常注文履歴 / DL購入履歴」或商品頁一鍵送來的同人書籍：
        自動寫入 Google 試算表「已購買清單(新)」或「待購買清單／電子書待購買清單」（帶入 T 社團與作者），
        並同時將封面存成永久 WebP 與更新社團↔作者對應表。
        """
        data = request.get_json(force=True) or {}
        items = data.get("items") if isinstance(data.get("items"), list) else []
        dest = str(data.get("destination") or "purchased").strip().lower()
        if not items:
            return jsonify({"ok": False, "error": "沒有可匯入的書籍清單"}), 400

        cfg = load_config()
        phys_pubs = cfg.get("physical_publishers") or ["東立"]
        today = datetime.now().strftime("%Y-%m-%d")
        payload_books: List[Dict[str, Any]] = []
        circles_to_merge: List[Dict[str, Any]] = []
        works_to_cache: List[Dict[str, Any]] = []

        source_kind = str(data.get("source_kind") or "doujin").strip().lower()
        is_bw_import = (source_kind == "bookwalker")
        bg_cover_jobs: List[tuple] = []
        tombstone_skipped = 0
        try:
            from core.db.repositories.source_links_repo import SourceLinksRepository
            _tomb_repo = SourceLinksRepository()
        except Exception:
            _tomb_repo = None
        for raw in items[:150]:
            if not isinstance(raw, dict):
                continue
            title = str(raw.get("title") or "").strip()
            if not title:
                continue
            # v4.15.0：Tombstone 來源指紋永久防重——曾於雙版本合併吸收之 BOOK☆WALKER／書店來源絕不再重複收錄
            if _tomb_repo is not None:
                hit_lk = _tomb_repo.find_match_for_book({
                    "title": title,
                    "url": str(raw.get("url") or "").strip(),
                    "isbn": str(raw.get("isbn") or "").strip(),
                    "product_id": str(raw.get("product_id") or "").strip(),
                })
                if hit_lk and hit_lk.get("is_tombstone"):
                    tombstone_skipped += 1
                    continue
            comm_ov = cfg.get("commercial_imprint_overrides") or []
            raw_circle = clean_circle_name(raw.get("circle_name") or raw.get("circle") or "")
            pub_raw = clean_circle_name(raw.get("publisher") or "")
            is_commercial = (
                bool(raw.get("is_commercial", False))
                or (bool(pub_raw) and not raw_circle)
                or is_commercial_imprint_name(raw_circle, comm_ov)
            )
            if is_commercial and not pub_raw and raw_circle:
                pub_raw = raw_circle
            circle_name = "" if (is_bw_import or is_commercial) else raw_circle
            authors_clean = split_author_names(raw.get("authors") or raw.get("author") or "")
            raw_author_str = " / ".join(authors_clean)
            raw_ill_str = str(raw.get("illustrator") or "").strip()
            final_author, final_illustrator, _ = classify_book_creators(
                raw_author_str,
                raw_ill_str,
                is_doujin=(not is_bw_import and not is_commercial),
                title=title,
                note=str(raw.get("note") or ""),
                edition=str(raw.get("edition") or ""),
            )
            store = str(raw.get("store") or "").strip() or ("BOOK☆WALKER" if is_bw_import else "同人書店")
            url = str(raw.get("url") or "").strip()
            cover_url = sanitize_melonbooks_cover_url(str(raw.get("cover_url") or raw.get("image_url") or "").strip())
            cover_b64 = str(raw.get("cover_base64") or "").strip()
            price_val = raw.get("price") or raw.get("sale_price") or raw.get("list_price") or ""
            order_date = str(raw.get("order_date") or raw.get("purchased_date") or "").strip()[:10]
            rel_date = str(raw.get("release_date") or raw.get("publish_date") or "").strip()[:10]
            is_ebook_item = bool(raw.get("is_ebook", False)) or is_bw_import or (dest == "ebook")
            media_type = "電子書" if is_ebook_item else "實體書"
            rec_id = generate_record_id()
            raw_ed = str(raw.get("edition") or "").strip()
            if is_commercial and (not raw_ed or "同人" in raw_ed):
                raw_ed = "普通版"

            b_item = BookItem.from_raw(
                {
                    "title": title,
                    "author": final_author,
                    "illustrator": final_illustrator,
                    "publisher": pub_raw if (is_bw_import or is_commercial) else (pub_raw or circle_name or store),
                    "publish_date": rel_date,
                    "list_price": price_val,
                    "sale_price": price_val,
                    "edition": raw_ed,
                    "store": store,
                    "url": url,
                    "image_url": cover_url,
                    "note": str(raw.get("note") or "").strip(),
                },
                default_store=store,
                physical_publishers=phys_pubs,
            )
            d = b_item.to_dict()
            d["circle"] = circle_name
            d["media_type"] = media_type
            d["record_id"] = rec_id
            d["purchased_date"] = order_date or today
            d["target_sheet"] = "ebook" if is_ebook_item else "physical"
            dj_flags, _ = resolve_book_flag_updates(existing_row=None, orig_title=title, new_title=title, incoming=raw, auto_lock=True)
            d["signed_book"] = dj_flags.get("signed_book", "")
            d["completed_book"] = dj_flags.get("completed_book", "")
            payload_books.append(d)

            ckey = cover_key_for_book(isbn=d.get("isbn", ""), book_key=d.get("book_key", ""), title=title, record_id=rec_id)
            if ckey and cover_b64:
                try:
                    raw_b = base64.b64decode(cover_b64.split(",", 1)[1] if "," in cover_b64 else cover_b64)
                    save_cover_bytes(raw_b, ckey, max_width=360, quality=84, overwrite=True)
                except Exception:
                    pass
            elif ckey and cover_url:
                bg_cover_jobs.append((cover_url, ckey, title, rec_id, d.get("book_key", ""), d.get("isbn", "")))

            if not is_bw_import and not is_commercial:
                # 嚴格僅將真正的同人社團（非商業出版社）寫入同人社團↔作者表與同人作品快取
                if circle_name:
                    circles_to_merge.append({
                        "circle_name": circle_name,
                        "authors": authors_clean,
                        "melon_circle_id": raw.get("melon_circle_id", ""),
                        "tora_circle_id": raw.get("tora_circle_id", ""),
                    })
                works_to_cache.append({
                    "store": "melonbooks" if "melonbooks" in url.lower() or "哈密瓜" in store else ("toranoana" if "toranoana" in url.lower() or "虎之穴" in store else "doujin"),
                    "product_id": raw.get("product_id", ""),
                    "title": title,
                    "circle_name": circle_name,
                    "melon_circle_id": raw.get("melon_circle_id", ""),
                    "tora_circle_id": raw.get("tora_circle_id", ""),
                    "authors": authors_clean,
                    "price": price_val,
                    "release_date": rel_date,
                    "url": url,
                    "cover_url": cover_url,
                })

        if bg_cover_jobs:
            def _run_import_covers(jobs_list=list(bg_cover_jobs)):
                t_c = time.monotonic()
                ok_c = 0
                fail_c = 0
                skipped_custom_c = 0
                custom_keys_imp = set(storage.get_kv("custom_cover_keys") or [])
                cloud_push: List[Dict[str, Any]] = []
                for job in jobs_list:
                    cu, ck, t_j = job[0], job[1], job[2]
                    rid_j = job[3] if len(job) > 3 else ""
                    bk_j = job[4] if len(job) > 4 else ""
                    isbn_j = job[5] if len(job) > 5 else ""
                    # v4.5.1：嚴格保護使用者手動上傳／手動替換的鎖定封面，絕不覆蓋！
                    if ck in custom_keys_imp:
                        skipped_custom_c += 1
                        continue
                    loc_u, resolved_u = save_cover_from_url_or_page(cu, ck, overwrite=True)
                    if loc_u:
                        ok_c += 1
                        cloud_push.append({
                            "cover_key": ck,
                            "record_id": rid_j,
                            "book_key": bk_j,
                            "isbn": isbn_j,
                            "title": t_j,
                            "cover_url": resolved_u or cu,
                        })
                    else:
                        fail_c += 1
                    time.sleep(0.08)
                if cloud_push:
                    _record_and_push_cover_urls(cloud_push, async_push=True)
                logger.info(
                    "MEDIA",
                    "import.covers_bg.done",
                    f"🖼️ 擴充套件匯入背景封面下載完成（{time.monotonic() - t_c:.1f}s）：成功 {ok_c} 張、略過手動鎖定 {skipped_custom_c} 張、失敗 {fail_c} 張",
                )
            job_manager.submit(
                kind="import_order_covers",
                label="下載訂單匯入封面",
                fn=lambda _h: _run_import_covers(),
                module="MEDIA",
            )

        if circles_to_merge:
            merged_c, c_add_imp, c_upd_imp = merge_doujin_circle_records(cfg.get("doujin_circles") or [], circles_to_merge)
            save_config({"doujin_circles": merged_c})
            if c_add_imp > 0 or c_upd_imp > 0:
                _schedule_doujin_circles_sheet_sync(
                    immediate=False,
                    delay_sec=20.0,
                    reason="訂單匯入自動收錄社團",
                )
        if works_to_cache:
            next_w, _ = merge_doujin_works_cache(storage.get_kv("doujin_works_cache") or {}, works_to_cache)
            storage.set_kv("doujin_works_cache", next_w)

        if not payload_books:
            if tombstone_skipped > 0:
                logger.info(
                    "SERIES",
                    "import.tombstone_skip",
                    f"已依雙版本合併防重墓碑自動略過 {tombstone_skipped} 本曾合併刪除之重複來源",
                )
                return jsonify({
                    "ok": True,
                    "added": 0,
                    "upgraded_dual": 0,
                    "skipped": tombstone_skipped,
                    "tombstone_skipped": tombstone_skipped,
                    "message": f"已依合併防重墓碑自動略過 {tombstone_skipped} 本重複來源",
                })
            return jsonify({"ok": False, "error": "清單中無有效書名"}), 400

        gas = get_gas()
        if not gas.is_configured():
            return jsonify({"ok": False, "error": "尚未設定 Google Apps Script 網址，無法寫入試算表"}), 400
        state_cur = storage.get_kv("sheet_state") or {}
        if _can_use_local_first(state_cur, explicit=bool(data.get("local_first"))):
            if dest == "purchased":
                lres = _local_merge_purchased_rows(state_cur, payload_books, today)
                added_cnt = lres["added"]
                upgraded_cnt = lres["upgraded_dual"]
                skipped_cnt = lres["skipped"]
            else:
                tgt_d = "ebook" if dest == "ebook" else "physical"
                lres = _local_add_wishlist_rows(state_cur, payload_books, target_sheet=tgt_d, today_str=today)
                added_cnt = lres["added"]
                upgraded_cnt = 0
                skipped_cnt = lres["skipped"]
            _save_sheet_state_with_meta(state_cur)
            op = sync_engine.enqueue({
                "op": "upsert",
                "sheet_type": "purchased" if dest == "purchased" else ("ebook" if dest == "ebook" else "physical"),
                "target_sheet": "purchased" if dest == "purchased" else ("ebook" if dest == "ebook" else "physical"),
                "books": payload_books,
                "orig_title": str(payload_books[0].get("title") or "") if payload_books else "",
            })
            label_src = "BOOK☆WALKER 電子書" if is_bw_import else "同人書"
            up_note = f"、升級 {upgraded_cnt} 本為「📦+📱 實體+電子」雙版本" if upgraded_cnt > 0 else ""
            logger.success("DOUJIN" if not is_bw_import else "匯入", "doujin.import_orders.local", f"⚡ 擴充套件本機秒匯入{label_src}至「{dest}」：新增 {added_cnt} 本{up_note}（略過重複 {skipped_cnt} 本｜排隊同步雲端）")
            return jsonify({
                "ok": True,
                "local_first": True,
                "op_id": op["op_id"],
                "added": added_cnt,
                "upgraded_dual": upgraded_cnt,
                "skipped": skipped_cnt,
                "result": lres,
                "sync_status": sync_engine.get_status(),
            })
        try:
            if dest == "purchased":
                res = gas.merge_purchased(payload_books)
                added_cnt = int(res.get("added", 0))
                upgraded_cnt = int(res.get("upgraded_dual", 0))
                skipped_cnt = int(res.get("skipped", 0))
            else:
                res = gas.add_books(payload_books, target_sheet=("ebook" if dest == "ebook" else "physical"))
                added_cnt = int(res.get("added", 0))
                upgraded_cnt = 0
                skipped_cnt = int(res.get("skipped", 0))
            _schedule_bg_sheet_refresh()
            label_src = "BOOK☆WALKER 電子書" if is_bw_import else "同人書"
            up_note = f"、升級 {upgraded_cnt} 本為「📦+📱 實體+電子」雙版本" if upgraded_cnt > 0 else ""
            logger.success("DOUJIN" if not is_bw_import else "匯入", "doujin.import_orders", f"已從擴充套件匯入{label_src}至「{dest}」：新增 {added_cnt} 本{up_note}（略過重複 {skipped_cnt} 本）")
            return jsonify({"ok": True, "added": added_cnt, "upgraded_dual": upgraded_cnt, "skipped": skipped_cnt, "result": res})
        except GasClientError as exc:
            logger.error("DOUJIN", "doujin.import_orders.fail", f"同人匯入寫入試算表失敗：{exc}")
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/doujin/store_audit_targets", methods=["GET"])
    def api_doujin_store_audit_targets():
        """v4.4.2：列出試算表快取中所有指向哈密瓜／虎之穴商品詳情頁的書籍（若帶 sweep=1 會先執行第 0 步離線大掃除）。"""
        store_filter = str(request.args.get("store") or "all").strip().lower()
        sweep_res = None
        if str(request.args.get("sweep") or "").strip().lower() in ("1", "true", "yes"):
            try:
                sweep_res = _sweep_offline_circles_and_imprints(record_undo=True, defer_sync=True)
                if sweep_res["updated"] or sweep_res["removed_circles"] or sweep_res["merged_circles"]:
                    logger.success(
                        "DOUJIN",
                        "doujin.offline_sweep.done",
                        f"🧹 擴充套件校正前置離線清理完成：商業書系歸位 {sweep_res['fixed_commercial']} 本、去作品數 {sweep_res['cleaned_suffix']} 本、移出商業社 {sweep_res['removed_circles']} 個、合併重複社團 {sweep_res['merged_circles']} 個",
                    )
            except Exception as exc:
                logger.warn("DOUJIN", "doujin.offline_sweep.warn", f"離線清理步驟發生警告：{exc}")
        state = storage.get_kv("sheet_state") or {}
        targets: List[Dict[str, Any]] = []
        for stype, lfield in (("purchased", "purchased"), ("physical", "wishlist"), ("ebook", "ebook_wishlist")):
            for r in (state.get(lfield) or []):
                url = str(r.get("連結") or "").strip()
                st_id, pid = extract_product_id_from_url(url)
                if not st_id or not pid:
                    continue
                if store_filter not in ("", "all") and st_id != store_filter:
                    continue
                targets.append({
                    "sheet_type": stype,
                    "store": st_id,
                    "product_id": pid,
                    "url": url,
                    "record_id": str(r.get("系統ID") or "").strip(),
                    "book_key": str(r.get("辨識鍵") or r.get("書名") or "").strip(),
                    "orig_title": str(r.get("書名") or "").strip(),
                    "orig_isbn": normalize_isbn(str(r.get("ISBN") or "")),
                    "cur_publisher": str(r.get("出版社") or "").strip(),
                    "cur_circle": str(r.get("社團") or "").strip(),
                    "cur_author": str(r.get("作者") or "").strip(),
                })
        return jsonify({"ok": True, "count": len(targets), "targets": targets, "sweep": sweep_res})

    @app.route("/api/doujin/promote_commercial", methods=["POST"])
    def api_doujin_promote_commercial():
        """
        v4.4.2：將指定名稱（如冷門商業書系 GALVAS）一鍵改歸商業出版社：
        1. 記住至 config.json["commercial_imprint_overrides"] 永不再誤判為同人社團；
        2. 立即將全表對應書籍清空 T 社團、保留 F 出版社、同人誌改普通版，並從同人社團設定表移出；
        3. 自動留存「♻️ 操作還原中心」快照並單批快速推送上雲端。
        """
        data = request.get_json(force=True) or {}
        raw_name = str(data.get("circle_name") or data.get("name") or "").strip()
        clean_name = clean_circle_name(raw_name)
        if not clean_name:
            return jsonify({"ok": False, "error": "請提供要改歸商業出版社的名稱"}), 400
        cfg = load_config()
        overrides = list(cfg.get("commercial_imprint_overrides") or [])
        norm_new = normalize_doujin_key(clean_name)
        if not any(normalize_doujin_key(x) == norm_new for x in overrides):
            overrides.append(clean_name)
            save_config({"commercial_imprint_overrides": overrides})
        try:
            res = _sweep_offline_circles_and_imprints(
                extra_commercial_names=[clean_name],
                record_undo=True,
                defer_sync=False,
                undo_label=f"🏢 改歸商業出版社：{clean_name}",
            )
        except GasClientError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        logger.success(
            "DOUJIN",
            "doujin.promote_commercial",
            f"🏢 已將「{clean_name}」永久改歸商業出版社：更新 {res['updated']} 本（歸位一般實體書架 {res['fixed_commercial']} 本・移出社團表 {res['removed_circles']} 個）",
        )
        return jsonify({
            "ok": True,
            "name": clean_name,
            **res,
            "sync_status": sync_engine.get_status(),
            "local_data_seq": local_data_seq[0],
        })

    def _parse_store_detail_html_py(store_id: str, html: str, product_id: str = "") -> Dict[str, Any]:
        """v4.13.3：委派外附 scrapers/doujin/<store>.py 熱抽換同人爬蟲模組解析商品詳情頁。"""
        comm_ov = (load_config() or {}).get("commercial_imprint_overrides") or []
        scraper = get_doujin_scraper(store_id)
        if scraper is not None:
            return scraper.parse_detail_html(html, product_id=product_id, commercial_overrides=comm_ov)
        return {
            "store_id": store_id,
            "product_id": product_id,
            "is_commercial": False,
            "circle_name": "",
            "publisher": "",
            "authors": [],
            "release_date": "",
            "cover_url": "",
        }

    def _sweep_offline_circles_and_imprints(
        *,
        extra_commercial_names: Optional[List[str]] = None,
        record_undo: bool = True,
        defer_sync: bool = False,
        undo_label: str = "🧹 離線清理社團作品數與商業書系歸位",
    ) -> Dict[str, Any]:
        """
        v4.4.2 第 0 步全表離線大掃除（不依賴商店網頁是否 404）：
        1. 剝除所有書籍 T 社團與 doujin_circles 尾端的「(作品数:N)」等動態計數雜訊，並自動合併分裂重複的社團；
        2. 依內建商業書系／出版社規則（GA文庫、電撃文庫、○○コミックス、BAVEL COMICS、メロンブックス 等）與個人白名單，
           將 404 漏網商業單行本一鍵清空 T 社團、歸位 F 出版社、同人誌版改普通版，並從同人社團設定表移出。
        """
        state = storage.get_kv("sheet_state") or {}
        cfg = load_config()
        comm_ov = list(cfg.get("commercial_imprint_overrides") or []) + list(extra_commercial_names or [])
        field_pairs = (("purchased", "purchased"), ("physical", "wishlist"), ("ebook", "ebook_wishlist"))

        gas_patch_items: List[Dict[str, Any]] = []
        revert_updates: List[Dict[str, Any]] = []
        fixed_commercial = 0
        cleaned_suffix = 0

        for stype, lfield in field_pairs:
            for r in (state.get(lfield) or []):
                cur_cir = str(r.get("社團") or "").strip()
                if not cur_cir:
                    continue
                clean_cir = clean_circle_name(cur_cir)
                cur_pub = str(r.get("出版社") or "").strip()
                cur_ed = str(r.get("版本") or "").strip()
                updates: Dict[str, Any] = {}
                rev_u: Dict[str, Any] = {}

                if is_commercial_imprint_name(clean_cir, comm_ov):
                    updates["circle"] = ""
                    rev_u["circle"] = cur_cir
                    if not cur_pub or cur_pub == cur_cir or clean_circle_name(cur_pub) == clean_cir:
                        if cur_pub != clean_cir:
                            updates["publisher"] = clean_cir
                            rev_u["publisher"] = cur_pub
                    if "同人" in cur_ed:
                        updates["edition"] = "普通版"
                        rev_u["edition"] = cur_ed
                    fixed_commercial += 1
                elif clean_cir != cur_cir:
                    updates["circle"] = clean_cir
                    rev_u["circle"] = cur_cir
                    if cur_pub == cur_cir:
                        updates["publisher"] = clean_cir
                        rev_u["publisher"] = cur_pub
                    cleaned_suffix += 1

                if updates:
                    col_rev_map = {"circle": "社團", "publisher": "出版社", "edition": "版本"}
                    for uk, cname in col_rev_map.items():
                        if uk in updates:
                            r[cname] = updates[uk]
                    rid = str(r.get("系統ID") or "").strip()
                    bk = str(r.get("辨識鍵") or r.get("書名") or "").strip()
                    ot = str(r.get("書名") or "").strip()
                    oi = normalize_isbn(str(r.get("ISBN") or ""))
                    gas_patch_items.append({
                        "sheet_type": stype,
                        "record_id": rid,
                        "book_key": bk,
                        "orig_title": ot,
                        "orig_isbn": oi,
                        "updates": updates,
                    })
                    revert_updates.append({
                        "sheet_type": stype,
                        "record_id": rid,
                        "book_key": bk,
                        "orig_title": ot,
                        "orig_isbn": oi,
                        "updates": rev_u,
                    })

        # 同步清理 config.json["doujin_circles"]：去作品數、移出商業書系、自動合併重複社團
        raw_circles = list(cfg.get("doujin_circles") or [])
        filtered_circles: List[Dict[str, Any]] = []
        removed_circles = 0
        for c in raw_circles:
            if not isinstance(c, dict):
                continue
            cname_clean = clean_circle_name(c.get("circle_name") or c.get("name") or "")
            if not cname_clean or is_commercial_imprint_name(cname_clean, comm_ov):
                removed_circles += 1
                continue
            filtered_circles.append(c)
        merged_circles, _, _ = merge_doujin_circle_records(filtered_circles, [])
        merged_dups = max(0, len(filtered_circles) - len(merged_circles))
        circles_changed = (
            removed_circles > 0
            or merged_dups > 0
            or len(merged_circles) != len(raw_circles)
            or any(
                (raw_circles[i].get("circle_name") != merged_circles[i].get("circle_name"))
                for i in range(min(len(raw_circles), len(merged_circles)))
            )
        )
        circles_sheet_synced = False
        if circles_changed:
            save_config({"doujin_circles": merged_circles})
            if defer_sync:
                _schedule_doujin_circles_sheet_sync(
                    immediate=False,
                    delay_sec=20.0,
                    reason=undo_label,
                )
            else:
                circles_sheet_synced, _ = _push_doujin_circles_to_sheet_now(
                    reason=undo_label,
                    also_backup_rules=True,
                    log_success=True,
                )

        # 順手清理本機 doujin_works_cache 內殘留的作品數後綴
        try:
            w_cache = storage.get_kv("doujin_works_cache") or {}
            if isinstance(w_cache, dict) and w_cache:
                w_dirty = False
                for wv in w_cache.values():
                    if isinstance(wv, dict) and wv.get("circle_name"):
                        nc = clean_circle_name(wv["circle_name"])
                        if nc != wv["circle_name"]:
                            wv["circle_name"] = nc
                            w_dirty = True
                if w_dirty:
                    storage.set_kv("doujin_works_cache", w_cache)
        except Exception:
            pass

        undo_id = ""
        if gas_patch_items:
            _save_sheet_state_with_meta(state)
            if record_undo and revert_updates:
                u_rec = _push_undo_snapshot(
                    op_type="batch_update",
                    label=f"{undo_label}（{len(gas_patch_items)} 本）",
                    summary=f"商業書系歸位 {fixed_commercial} 本、剝除作品數尾綴 {cleaned_suffix} 本、移出商業社 {removed_circles} 個、合併重複社團 {merged_dups} 個",
                    revert_updates=revert_updates,
                )
                undo_id = u_rec["id"]
            if _can_use_local_first(state):
                sync_engine.enqueue({
                    "op": "batch_patch",
                    "sheet_type": "purchased",
                    "items": gas_patch_items,
                    "orig_title": f"{undo_label} {len(gas_patch_items)} 本",
                }, delay_override=(15.0 if defer_sync else None))
            elif get_gas().is_configured():
                get_gas().batch_update_books(gas_patch_items)

        if gas_patch_items or circles_changed:
            _bump_local_data_seq()

        return {
            "updated": len(gas_patch_items),
            "fixed_commercial": fixed_commercial,
            "cleaned_suffix": cleaned_suffix,
            "removed_circles": removed_circles,
            "merged_circles": merged_dups,
            "circles_sheet_synced": circles_sheet_synced,
            "undo_id": undo_id,
        }

    def _apply_store_audit_items_internal(
        items: List[Dict[str, Any]],
        *,
        sync_covers_inline: bool = False,
        record_undo: bool = True,
        defer_sync: bool = False,
    ) -> Dict[str, Any]:
        """v4.4.2：統一執行商業單行本歸位（清社團・改商業版・移出同人設定）、去作品數尾綴、過濾職稱偽作者、補齊繪師與覆蓋無遮罩 R18 封面。"""
        state = storage.get_kv("sheet_state") or {}
        cfg = load_config()
        comm_ov = list(cfg.get("commercial_imprint_overrides") or [])
        field_map = {"purchased": "purchased", "physical": "wishlist", "ebook": "ebook_wishlist"}

        gas_patch_items: List[Dict[str, Any]] = []
        revert_updates: List[Dict[str, Any]] = []
        circles_to_upsert: List[Dict[str, Any]] = []
        commercial_names_to_drop: set = set()
        cover_jobs: List[tuple] = []
        fixed_commercial = 0
        fixed_authors = 0
        fixed_covers = 0

        for it in items[:1000]:
            if not isinstance(it, dict):
                continue
            stype = str(it.get("sheet_type") or "purchased").strip().lower()
            lf = field_map.get(stype, "purchased")
            rid = str(it.get("record_id") or "").strip()
            bk = str(it.get("book_key") or "").strip()
            ot = str(it.get("orig_title") or it.get("title") or "").strip()
            oi = normalize_isbn(str(it.get("orig_isbn") or ""))
            matched_row = None
            for r in (state.get(lf) or []):
                if (rid and str(r.get("系統ID") or "").strip() == rid) or (bk and str(r.get("辨識鍵") or "").strip() == bk) or (ot and str(r.get("書名") or "").strip() == ot):
                    matched_row = r
                    if not rid:
                        rid = str(r.get("系統ID") or "").strip()
                    break
            if matched_row is None:
                continue

            raw_in_circle = clean_circle_name(it.get("circle_name") or it.get("circle") or "")
            new_pub = clean_circle_name(it.get("publisher") or "")
            is_commercial = bool(it.get("is_commercial", False)) or is_commercial_imprint_name(raw_in_circle, comm_ov)
            if is_commercial and not new_pub and raw_in_circle:
                new_pub = raw_in_circle
            new_circle = "" if is_commercial else raw_in_circle
            authors_clean = split_author_names(it.get("authors") or it.get("author") or [])
            new_author = " / ".join(authors_clean)
            new_date = str(it.get("release_date") or "").strip()[:10]

            cur_pub = str(matched_row.get("出版社") or "").strip()
            cur_cir = str(matched_row.get("社團") or "").strip()
            cur_ed = str(matched_row.get("版本") or "").strip()
            cur_au = str(matched_row.get("作者") or "").strip()
            cur_au_clean = " / ".join(split_author_names(cur_au))
            cur_pd = str(matched_row.get("出版日") or "").strip()

            updates: Dict[str, Any] = {}
            rev_u: Dict[str, Any] = {}
            if is_commercial:
                if cur_cir:
                    updates["circle"] = ""
                    rev_u["circle"] = cur_cir
                    commercial_names_to_drop.add(cur_cir.lower())
                    fixed_commercial += 1
                if new_pub and new_pub != cur_pub:
                    updates["publisher"] = new_pub
                    rev_u["publisher"] = cur_pub
                    commercial_names_to_drop.add(new_pub.lower())
                if "同人" in cur_ed:
                    updates["edition"] = "普通版"
                    rev_u["edition"] = cur_ed
            else:
                if new_circle and new_circle != cur_cir:
                    updates["circle"] = new_circle
                    rev_u["circle"] = cur_cir
                if new_circle:
                    circles_to_upsert.append({
                        "circle_name": new_circle,
                        "authors": authors_clean,
                        "melon_circle_id": str(it.get("melon_circle_id") or "").strip(),
                        "tora_circle_id": str(it.get("tora_circle_id") or "").strip(),
                    })
            if new_author and (not cur_au_clean or cur_au != cur_au_clean):
                updates["author"] = new_author
                rev_u["author"] = cur_au
                fixed_authors += 1
            if new_date and not cur_pd:
                updates["publish_date"] = new_date
                rev_u["publish_date"] = cur_pd

            if updates:
                col_rev_map = {"circle": "社團", "publisher": "出版社", "author": "作者", "publish_date": "出版日", "edition": "版本"}
                for uk, cname in col_rev_map.items():
                    if uk in updates:
                        matched_row[cname] = updates[uk]
                gas_patch_items.append({
                    "sheet_type": stype,
                    "record_id": rid,
                    "book_key": bk or str(matched_row.get("辨識鍵") or ""),
                    "orig_title": ot or str(matched_row.get("書名") or ""),
                    "orig_isbn": oi or normalize_isbn(str(matched_row.get("ISBN") or "")),
                    "updates": updates,
                })
                revert_updates.append({
                    "sheet_type": stype,
                    "record_id": rid,
                    "book_key": bk or str(matched_row.get("辨識鍵") or ""),
                    "orig_title": ot or str(matched_row.get("書名") or ""),
                    "orig_isbn": oi or normalize_isbn(str(matched_row.get("ISBN") or "")),
                    "updates": rev_u,
                })

            ckey = cover_key_for_book(
                isbn=normalize_isbn(str(matched_row.get("ISBN") or "")),
                book_key=str(matched_row.get("辨識鍵") or ""),
                title=str(matched_row.get("書名") or ""),
                record_id=rid,
            )
            custom_keys_aud = set(storage.get_kv("custom_cover_keys") or [])
            cov_b64 = str(it.get("cover_base64") or "").strip()
            cov_u = sanitize_melonbooks_cover_url(str(it.get("cover_url") or "").strip())
            # v4.5.1：嚴格保護使用者手動上傳／手動替換的鎖定封面，校正絕不覆蓋！
            if ckey and ckey in custom_keys_aud:
                pass
            elif ckey and cov_b64:
                try:
                    raw_b = base64.b64decode(cov_b64.split(",", 1)[1] if "," in cov_b64 else cov_b64)
                    if save_cover_bytes(raw_b, ckey, max_width=360, quality=84, overwrite=True):
                        fixed_covers += 1
                except Exception:
                    pass
            elif ckey and cov_u:
                cover_jobs.append((
                    cov_u,
                    ckey,
                    str(matched_row.get("書名") or ""),
                    rid,
                    str(matched_row.get("辨識鍵") or ""),
                    normalize_isbn(str(matched_row.get("ISBN") or "")),
                ))

        # 清理誤登的商業出版社、順手清掉所有社團裡殘留的職稱偽作者，並補齊同人社團繪師
        raw_circles = list(cfg.get("doujin_circles") or [])
        cur_circles: List[Dict[str, Any]] = []
        removed_circles = 0
        circles_cleaned = False
        for c in raw_circles:
            cname_clean = clean_circle_name(c.get("circle_name") or "")
            cname_l = cname_clean.lower()
            if not cname_clean or cname_l in commercial_names_to_drop or is_commercial_imprint_name(cname_clean, comm_ov):
                removed_circles += 1
                continue
            san = sanitize_circle_entry(c)
            if san:
                if san.get("authors") != c.get("authors") or san.get("circle_name") != c.get("circle_name"):
                    circles_cleaned = True
                cur_circles.append(san)
        cur_circles, c_add_aud, c_upd_aud = merge_doujin_circle_records(cur_circles, circles_to_upsert)
        if removed_circles or c_add_aud or c_upd_aud or circles_cleaned or len(cur_circles) != len(raw_circles):
            save_config({"doujin_circles": cur_circles})
            _schedule_doujin_circles_sheet_sync(
                immediate=(not defer_sync),
                delay_sec=20.0,
                reason="同人舊表校正更新社團",
            )

        undo_id = ""
        if gas_patch_items:
            _save_sheet_state_with_meta(state)
            if record_undo and revert_updates:
                u_rec = _push_undo_snapshot(
                    op_type="batch_update",
                    label=f"🧹 哈密瓜／虎之穴舊表校正（{len(gas_patch_items)} 本）",
                    summary=f"修正商業社誤判 {fixed_commercial} 本、補齊作者 {fixed_authors} 本",
                    revert_updates=revert_updates,
                )
                undo_id = u_rec["id"]
            if _can_use_local_first(state):
                sync_engine.enqueue({
                    "op": "batch_patch",
                    "sheet_type": "purchased",
                    "items": gas_patch_items,
                    "orig_title": f"商店舊表校正 {len(gas_patch_items)} 本",
                }, delay_override=(18.0 if defer_sync else None))
            elif get_gas().is_configured():
                get_gas().batch_update_books(gas_patch_items)

        if cover_jobs:
            if sync_covers_inline:
                ok_n = 0
                cloud_covs: List[Dict[str, Any]] = []
                for job in cover_jobs:
                    cu, ck, t_j = job[0], job[1], job[2]
                    rid_j = job[3] if len(job) > 3 else ""
                    bk_j = job[4] if len(job) > 4 else ""
                    isbn_j = job[5] if len(job) > 5 else ""
                    loc_u, resolved_u = save_cover_from_url_or_page(cu, ck, overwrite=True)
                    if loc_u:
                        ok_n += 1
                        cloud_covs.append({
                            "cover_key": ck,
                            "record_id": rid_j,
                            "book_key": bk_j,
                            "isbn": isbn_j,
                            "title": t_j,
                            "cover_url": resolved_u or cu,
                        })
                    time.sleep(0.05)
                if cloud_covs:
                    _record_and_push_cover_urls(cloud_covs, async_push=True)
                fixed_covers += ok_n
            else:
                def _bg_audit_covers(jobs=list(cover_jobs)):
                    t0 = time.monotonic()
                    ok_n = 0
                    fail_n = 0
                    cloud_covs: List[Dict[str, Any]] = []
                    for job in jobs:
                        cu, ck, t_j = job[0], job[1], job[2]
                        rid_j = job[3] if len(job) > 3 else ""
                        bk_j = job[4] if len(job) > 4 else ""
                        isbn_j = job[5] if len(job) > 5 else ""
                        loc_u, resolved_u = save_cover_from_url_or_page(cu, ck, overwrite=True)
                        if loc_u:
                            ok_n += 1
                            cloud_covs.append({
                                "cover_key": ck,
                                "record_id": rid_j,
                                "book_key": bk_j,
                                "isbn": isbn_j,
                                "title": t_j,
                                "cover_url": resolved_u or cu,
                            })
                        else:
                            fail_n += 1
                        time.sleep(0.06)
                    if cloud_covs:
                        _record_and_push_cover_urls(cloud_covs, async_push=True)
                    if ok_n > 0:
                        _bump_local_data_seq()
                    logger.info(
                        "MEDIA",
                        "doujin.audit_covers.done",
                        f"🖼️ 哈密瓜／虎之穴校正背景重抓無遮罩封面完成（{time.monotonic() - t0:.1f}s）：成功 {ok_n} 張、失敗 {fail_n} 張",
                    )
                job_manager.submit(
                    kind="doujin_audit_covers",
                    label="重抓同人無遮罩封面",
                    fn=lambda _h: _bg_audit_covers(),
                    module="MEDIA",
                )

        if gas_patch_items or fixed_covers > 0 or removed_circles > 0 or circles_to_upsert or circles_cleaned:
            _bump_local_data_seq()

        return {
            "updated": len(gas_patch_items),
            "fixed_commercial": fixed_commercial,
            "removed_circles": removed_circles,
            "fixed_authors": fixed_authors,
            "fixed_covers": fixed_covers + (0 if sync_covers_inline else len(cover_jobs)),
            "undo_id": undo_id,
        }

    @app.route("/api/doujin/apply_store_audit", methods=["POST"])
    def api_doujin_apply_store_audit():
        """
        v4.4.1：套用哈密瓜／虎之穴商品頁校正結果（支援分段小批回寫，無 250 本上限）：
        - 商業成年漫畫（頁面上寫 出版社／レーベル、無 サークル名）：清空誤填的 T 社團、回寫正確 F 出版社、版別自同人誌改回普通版、移出同人社團設定表。
        - 同人本（頁面上寫 サークル名）：確認 T 社團、過濾職稱偽作者並補齊空白 E 作者，同步更新社團↔繪師對照表。
        - 無論商業或同人，皆以無遮罩 R18 圖片覆蓋舊警示封面並自動觸發前端刷新與寫入 LOG。
        """
        data = request.get_json(force=True) or {}
        items = data.get("items") if isinstance(data.get("items"), list) else []
        defer_sync = bool(data.get("defer_sync", False))
        if not items:
            return jsonify({"ok": False, "error": "沒有待套用的校正結果"}), 400
        try:
            res = _apply_store_audit_items_internal(items, sync_covers_inline=False, record_undo=True, defer_sync=defer_sync)
        except GasClientError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

        logger.success(
            "DOUJIN",
            "doujin.store_audit.applied",
            f"🧹 商店舊表校正完成：更新 {res['updated']} 本（商業社歸位 {res['fixed_commercial']} 本、移出誤登社團 {res['removed_circles']} 個、補齊繪師 {res['fixed_authors']} 本、重抓封面 {res['fixed_covers']} 張）",
        )
        return jsonify({
            "ok": True,
            **res,
            "sync_status": sync_engine.get_status(),
            "local_data_seq": local_data_seq[0],
        })

    # ==================== v4.4.1 本機背景分段校正哈密瓜／虎之穴（免開擴充視窗・不受 MV3 休眠影響） ====================
    local_audit_lock = threading.Lock()
    local_audit_state: Dict[str, Any] = {
        "running": False,
        "stop_requested": False,
        "done": 0,
        "total": 0,
        "updated": 0,
        "fixed_commercial": 0,
        "removed_circles": 0,
        "fixed_authors": 0,
        "fixed_covers": 0,
        "failed": 0,
        "current_title": "",
        "started_at": "",
        "finished_at": "",
        "last_message": "",
    }

    @app.route("/api/doujin/local_audit_status", methods=["GET"])
    def api_doujin_local_audit_status():
        with local_audit_lock:
            snap = dict(local_audit_state)
        return jsonify({"ok": True, "audit": snap, "local_data_seq": local_data_seq[0]})

    @app.route("/api/doujin/stop_local_audit", methods=["POST"])
    def api_doujin_stop_local_audit():
        with local_audit_lock:
            local_audit_state["stop_requested"] = True
            snap = dict(local_audit_state)
        return jsonify({"ok": True, "audit": snap})

    def _lookup_melon_circle_meta_py(circle_name: str, melon_circle_id: str = "") -> Dict[str, Any]:
        """v4.13.3：委派外附 scrapers/doujin/melonbooks.py 反查社團繪師、circle_id、社群連結與作品清單。"""
        scraper = get_doujin_scraper("melonbooks")
        if scraper is None:
            return {}
        hdrs = _build_cover_request_headers("https://www.melonbooks.co.jp/", "https://www.melonbooks.co.jp/")
        return scraper.lookup_circle_meta(circle_name, circle_id=melon_circle_id, headers=hdrs, timeout=14)

    def _apply_resolved_circle_authors_batch(resolved_list: List[Dict[str, Any]], *, defer_sync: bool = True) -> Tuple[int, int]:
        """將階段 2 反查到的社團繪師／連結寫回 config.json，並順手回補同社團空白作者書籍。回傳 (circles_filled, books_filled)。"""
        if not resolved_list:
            return 0, 0
        cfg = load_config()
        cur_circles = list(cfg.get("doujin_circles") or [])
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        incoming_circles: List[Dict[str, Any]] = []
        authors_by_ck: Dict[str, str] = {}
        circles_filled = 0

        for item in resolved_list:
            cname = clean_circle_name(item.get("circle_name") or "")
            auths = split_author_names(item.get("authors") or [])
            cid = str(item.get("melon_circle_id") or "").strip()
            if not cname:
                continue
            if auths:
                circles_filled += 1
                authors_by_ck[normalize_doujin_key(cname)] = " / ".join(auths)
            if auths or cid or item.get("pixiv_url") or item.get("twitter_url") or item.get("site_url"):
                incoming_circles.append({
                    "circle_name": cname,
                    "authors": auths,
                    "melon_circle_id": cid,
                    "pixiv_url": str(item.get("pixiv_url") or "").strip(),
                    "twitter_url": str(item.get("twitter_url") or "").strip(),
                    "site_url": str(item.get("site_url") or "").strip(),
                    "last_crawled_at": now_str,
                })

        if incoming_circles:
            merged_c, c_add_p2, c_upd_p2 = merge_doujin_circle_records(cur_circles, incoming_circles)
            save_config({"doujin_circles": merged_c})
            if c_add_p2 or c_upd_p2:
                _schedule_doujin_circles_sheet_sync(
                    immediate=(not defer_sync),
                    delay_sec=20.0,
                    reason="社團主頁反查補繪師",
                )

        books_filled = 0
        if authors_by_ck:
            state = storage.get_kv("sheet_state") or {}
            gas_patches: List[Dict[str, Any]] = []
            rev_patches: List[Dict[str, Any]] = []
            for stype, lfield in (("purchased", "purchased"), ("physical", "wishlist"), ("ebook", "ebook_wishlist")):
                for r in (state.get(lfield) or []):
                    ck = normalize_doujin_key(r.get("社團") or "")
                    if not ck or ck not in authors_by_ck:
                        continue
                    cur_au = str(r.get("作者") or "").strip()
                    if split_author_names(cur_au):
                        continue
                    new_au = authors_by_ck[ck]
                    r["作者"] = new_au
                    rid = str(r.get("系統ID") or "").strip()
                    bk = str(r.get("辨識鍵") or r.get("書名") or "").strip()
                    ot = str(r.get("書名") or "").strip()
                    oi = normalize_isbn(str(r.get("ISBN") or ""))
                    gas_patches.append({
                        "sheet_type": stype,
                        "record_id": rid,
                        "book_key": bk,
                        "orig_title": ot,
                        "orig_isbn": oi,
                        "updates": {"author": new_au},
                    })
                    rev_patches.append({
                        "sheet_type": stype,
                        "record_id": rid,
                        "book_key": bk,
                        "orig_title": ot,
                        "orig_isbn": oi,
                        "updates": {"author": cur_au},
                    })
                    books_filled += 1
            if gas_patches:
                _save_sheet_state_with_meta(state)
                _push_undo_snapshot(
                    op_type="batch_update",
                    label=f"🎨 社團主頁反查補齊書籍作者（{len(gas_patches)} 本）",
                    summary=f"透過哈密瓜社團主頁補齊 {circles_filled} 個社團繪師與 {len(gas_patches)} 本空白作者書籍",
                    revert_updates=rev_patches,
                )
                if _can_use_local_first(state):
                    sync_engine.enqueue({
                        "op": "batch_patch",
                        "sheet_type": "purchased",
                        "items": gas_patches,
                        "orig_title": f"社團反查補作者 {len(gas_patches)} 本",
                    }, delay_override=(18.0 if defer_sync else None))
                elif get_gas().is_configured():
                    get_gas().batch_update_books(gas_patches)

        if incoming_circles or books_filled:
            _bump_local_data_seq()
        return circles_filled, books_filled

    @app.route("/api/doujin/start_local_audit", methods=["POST"])
    def api_doujin_start_local_audit():
        """
        v4.4.5：支援三種模式：
        - mode='full'（預設）：第 0 步離線大掃除 → 階段 1 逐頁校正商品 → 階段 2 反查空白繪師社團 → 階段 3 社團作品清單反查簽名／缺圖封面
        - mode='post_audit'（擴充套件完成階段 1 後自動接棒）：跳過第 0/1 步，直接執行階段 2 ＋ 階段 3
        - mode='covers_only'（一鍵快跑）：跳過第 0/1/2 步，直接針對缺封面同人／簽名本跑階段 3 社團清單反查封面！
        """
        with local_audit_lock:
            if local_audit_state["running"]:
                return jsonify({"ok": True, "already_running": True, "audit": dict(local_audit_state)})
        if drip_status.get("running"):
            return jsonify({
                "ok": False,
                "busy": True,
                "error": "商業書高速補封面正在執行中，請稍候完成或先按「⏹️ 暫停補圖」再啟動同人校正／反查",
            }), 409

        req_data = request.get_json(silent=True) or {}
        audit_mode = str(req_data.get("mode") or "full").strip().lower()
        if audit_mode not in ("full", "post_audit", "covers_only"):
            audit_mode = "full"
        run_stage01 = (audit_mode == "full")
        run_stage2 = (audit_mode in ("full", "post_audit"))
        run_stage3 = True

        # 第 0 步：先秒速完成離線大掃除（僅 full 模式執行）
        sweep_res = {"updated": 0, "fixed_commercial": 0, "cleaned_suffix": 0, "removed_circles": 0, "merged_circles": 0}
        if run_stage01:
            try:
                sweep_res = _sweep_offline_circles_and_imprints(record_undo=True, defer_sync=True)
                if sweep_res["updated"] or sweep_res["removed_circles"] or sweep_res["merged_circles"]:
                    logger.success(
                        "DOUJIN",
                        "doujin.offline_sweep.done",
                        f"🧹 離線清理完成：商業書系歸位 {sweep_res['fixed_commercial']} 本、剝除作品數尾綴 {sweep_res['cleaned_suffix']} 本、移出商業社 {sweep_res['removed_circles']} 個、合併重複社團 {sweep_res['merged_circles']} 個",
                    )
            except Exception as exc:
                logger.warn("DOUJIN", "doujin.offline_sweep.warn", f"離線清理步驟發生警告：{exc}")

        state_cur = storage.get_kv("sheet_state") or {}
        targets: List[Dict[str, Any]] = []
        if run_stage01:
            for stype, lfield in (("purchased", "purchased"), ("physical", "wishlist"), ("ebook", "ebook_wishlist")):
                for r in (state_cur.get(lfield) or []):
                    url = str(r.get("連結") or "").strip()
                    st_id, pid = extract_product_id_from_url(url)
                    if not st_id or not pid:
                        continue
                    targets.append({
                        "sheet_type": stype,
                        "store": st_id,
                        "product_id": pid,
                        "url": url,
                        "record_id": str(r.get("系統ID") or "").strip(),
                        "book_key": str(r.get("辨識鍵") or r.get("書名") or "").strip(),
                        "orig_title": str(r.get("書名") or "").strip(),
                        "orig_isbn": normalize_isbn(str(r.get("ISBN") or "")),
                    })

        # 預查是否仍有空白繪師社團與缺封面同人書
        cfg_now = load_config()
        has_blank_circles = False
        if run_stage2:
            cat_pre = build_doujin_catalog(
                state_cur,
                circles_cfg=cfg_now.get("doujin_circles") or [],
                works_cache=storage.get_kv("doujin_works_cache") or {},
                doujin_settings=cfg_now.get("doujin_settings") or {},
                commercial_overrides=cfg_now.get("commercial_imprint_overrides") or [],
            )
            has_blank_circles = any(not (c.get("authors") or []) for c in (cat_pre.get("circles") or []))

        custom_keys_dj_pre = set(storage.get_kv("custom_cover_keys") or [])
        missing_dj_cover_cnt = 0
        for _lfield in ("purchased", "wishlist", "ebook_wishlist"):
            for r in (state_cur.get(_lfield) or []):
                cir_chk = clean_circle_name(r.get("社團") or "")
                u_low = str(r.get("連結") or "").lower()
                if not cir_chk and ("melonbooks" not in u_low and "toranoana" not in u_low and "同人" not in str(r.get("版本") or "")):
                    continue
                ck_chk = cover_key_for_book(
                    isbn=normalize_isbn(str(r.get("ISBN") or "")),
                    book_key=str(r.get("辨識鍵") or ""),
                    title=str(r.get("書名") or ""),
                    record_id=str(r.get("系統ID") or ""),
                )
                if ck_chk and ck_chk not in custom_keys_dj_pre and not resolve_local_cover_path(ck_chk):
                    missing_dj_cover_cnt += 1
        has_missing_dj_covers = missing_dj_cover_cnt > 0

        if not targets and not has_blank_circles and not has_missing_dj_covers:
            _flush_pending_doujin_circles_sync(wait=False)
            if sweep_res["updated"] and _can_use_local_first(state_cur):
                job_manager.submit(
                    kind="sync_flush_bg",
                    label="同人校正後推送雲端",
                    fn=lambda _h: sync_engine.flush_now(),
                    lock_key="sync_flush_bg",
                    module="SYNC",
                )
            if audit_mode == "covers_only":
                msg_only = "✅ 目前所有同人／社團書籍皆已有本機封面圖，無缺圖項目需要反查！"
            elif sweep_res["updated"] or sweep_res["removed_circles"] or sweep_res["merged_circles"]:
                msg_only = f"✅ 已完成離線清理（商業歸位 {sweep_res['fixed_commercial']} 本・去作品數 {sweep_res['cleaned_suffix']} 本・合併社團 {sweep_res['merged_circles']} 個），目前無需進一步掃描"
            else:
                msg_only = "目前表單內沒有待校正項目、空白繪師社團或缺封面同人書"
            return jsonify({"ok": True, "started": False, "mode": audit_mode, "message": msg_only, "sweep": sweep_res, "audit": dict(local_audit_state)})

        init_msg = (
            f"🖼️ 啟動缺圖同人封面快速反查（共 {missing_dj_cover_cnt} 本缺封面，直接依隱藏前後綴後之純書名查詢社團作品清單）..."
            if audit_mode == "covers_only"
            else (
                f"🔎 接棒執行階段 2（空白繪師社團反查）＋ 階段 3（{missing_dj_cover_cnt} 本缺圖同人封面反查）..."
                if audit_mode == "post_audit"
                else (
                    f"第 0 步已離線歸位 {sweep_res['fixed_commercial']} 本商業書・去作品數 {sweep_res['cleaned_suffix']} 本；"
                    f"開始階段 1 逐頁校正 {len(targets)} 本（完成後自動進入階段 2 補繪師與階段 3 反查缺圖封面）..."
                )
            )
        )

        with local_audit_lock:
            local_audit_state.update({
                "running": True,
                "stop_requested": False,
                "mode": audit_mode,
                "done": 0,
                "total": max(1, len(targets) if run_stage01 and targets else missing_dj_cover_cnt),
                "updated": int(sweep_res.get("updated") or 0),
                "fixed_commercial": int(sweep_res.get("fixed_commercial") or 0),
                "removed_circles": int(sweep_res.get("removed_circles") or 0),
                "cleaned_suffix": int(sweep_res.get("cleaned_suffix") or 0),
                "merged_circles": int(sweep_res.get("merged_circles") or 0),
                "fixed_authors": 0,
                "fixed_circles_authors": 0,
                "fixed_covers": 0,
                "circle_covers_recovered": 0,
                "failed": 0,
                "current_title": "準備開始...",
                "started_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "finished_at": "",
                "last_message": init_msg,
            })

        def _audit_worker():
            t_start = time.monotonic()
            chunk: List[Dict[str, Any]] = []
            chunk_size = 10
            logger.info("DOUJIN", "doujin.local_audit.start", f"🧹 啟動本機背景分段校正：階段 1 共 {len(targets)} 本商品頁，完成後自動執行階段 2 空白繪師社團反查")

            def _flush_chunk():
                if not chunk:
                    return
                batch = list(chunk)
                chunk.clear()
                try:
                    r_ap = _apply_store_audit_items_internal(batch, sync_covers_inline=True, record_undo=True, defer_sync=True)
                    with local_audit_lock:
                        local_audit_state["updated"] += int(r_ap.get("updated") or 0)
                        local_audit_state["fixed_commercial"] += int(r_ap.get("fixed_commercial") or 0)
                        local_audit_state["removed_circles"] += int(r_ap.get("removed_circles") or 0)
                        local_audit_state["fixed_authors"] += int(r_ap.get("fixed_authors") or 0)
                        local_audit_state["fixed_covers"] += int(r_ap.get("fixed_covers") or 0)
                        local_audit_state["last_message"] = (
                            f"階段 1/2 商品頁 ({local_audit_state['done']}/{local_audit_state['total']})："
                            f"商業歸位 {local_audit_state['fixed_commercial']}・去作品數 {local_audit_state.get('cleaned_suffix', 0)}・"
                            f"補繪師 {local_audit_state['fixed_authors']}・無遮罩封面 {local_audit_state['fixed_covers']}"
                        )
                except Exception as exc:
                    logger.warn("DOUJIN", "doujin.local_audit.chunk_warn", f"分段套用校正失敗：{exc}")

            try:
                # 階段 1：逐頁核對商品詳情頁
                for idx, t in enumerate(targets, start=1):
                    with local_audit_lock:
                        if local_audit_state["stop_requested"]:
                            break
                        local_audit_state["current_title"] = f"[階段1] {t['orig_title']}"
                    try:
                        hdrs = _build_cover_request_headers(t["url"], t["url"])
                        hdrs["Accept"] = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
                        resp = requests.get(t["url"], headers=hdrs, timeout=14, allow_redirects=True)
                        if resp.status_code == 200 and resp.text:
                            parsed = _parse_store_detail_html_py(t["store"], resp.text, t["product_id"])
                            chunk.append({
                                "sheet_type": t["sheet_type"],
                                "record_id": t["record_id"],
                                "book_key": t["book_key"],
                                "orig_title": t["orig_title"],
                                "orig_isbn": t["orig_isbn"],
                                **parsed,
                            })
                        else:
                            with local_audit_lock:
                                local_audit_state["failed"] += 1
                    except Exception:
                        with local_audit_lock:
                            local_audit_state["failed"] += 1

                    with local_audit_lock:
                        local_audit_state["done"] = idx

                    if len(chunk) >= chunk_size:
                        _flush_chunk()
                    time.sleep(0.18)

                _flush_chunk()

                # 階段 2（v4.4.3）：針對仍空白繪師的社團（舊書 404 或商品頁漏填作家名），走哈密瓜社團搜尋／社團主頁反查補完
                fetched_circle_works: Dict[str, List[Dict[str, Any]]] = {}
                with local_audit_lock:
                    should_run_p2 = run_stage2 and (not bool(local_audit_state["stop_requested"]))
                if should_run_p2:
                    cfg_p2 = load_config()
                    st_p2 = storage.get_kv("sheet_state") or {}
                    cat_p2 = build_doujin_catalog(
                        st_p2,
                        circles_cfg=cfg_p2.get("doujin_circles") or [],
                        works_cache=storage.get_kv("doujin_works_cache") or {},
                        doujin_settings=cfg_p2.get("doujin_settings") or {},
                        commercial_overrides=cfg_p2.get("commercial_imprint_overrides") or [],
                    )
                    blank_circles = [c for c in (cat_p2.get("circles") or []) if not (c.get("authors") or [])]
                    if blank_circles:
                        base_done = len(targets)
                        with local_audit_lock:
                            local_audit_state["total"] = base_done + len(blank_circles)
                            local_audit_state["last_message"] = (
                                f"階段 2/2 社團反查啟動：共 {len(blank_circles)} 個空白繪師社團待補完（含 404 商品回補）..."
                            )
                        logger.info("DOUJIN", "doujin.circle_backfill.start", f"🔎 開始階段 2 社團主頁反查：共 {len(blank_circles)} 個空白繪師社團")
                        resolved_chunk: List[Dict[str, Any]] = []

                        def _flush_p2_chunk():
                            if not resolved_chunk:
                                return
                            batch_c = list(resolved_chunk)
                            resolved_chunk.clear()
                            try:
                                cf, bf = _apply_resolved_circle_authors_batch(batch_c, defer_sync=True)
                                with local_audit_lock:
                                    local_audit_state["fixed_circles_authors"] = int(local_audit_state.get("fixed_circles_authors") or 0) + cf
                                    local_audit_state["fixed_authors"] += bf
                                    local_audit_state["updated"] += bf
                            except Exception as exc:
                                logger.warn("DOUJIN", "doujin.circle_backfill.chunk_warn", f"階段 2 寫回社團繪師失敗：{exc}")

                        for c_idx, c_obj in enumerate(blank_circles, start=1):
                            with local_audit_lock:
                                if local_audit_state["stop_requested"]:
                                    break
                                local_audit_state["current_title"] = f"[階段2 反查社團] {c_obj['circle_name']}"
                            try:
                                meta = _lookup_melon_circle_meta_py(c_obj["circle_name"], c_obj.get("melon_circle_id") or "")
                                if meta and (meta.get("authors") or meta.get("melon_circle_id") or meta.get("pixiv_url") or meta.get("twitter_url")):
                                    resolved_chunk.append(meta)
                                if meta and meta.get("works"):
                                    fetched_circle_works[normalize_doujin_key(c_obj["circle_name"])] = list(meta["works"])
                            except Exception:
                                pass

                            with local_audit_lock:
                                local_audit_state["done"] = base_done + c_idx
                                local_audit_state["last_message"] = (
                                    f"階段 2/3 社團反查 ({c_idx}/{len(blank_circles)})："
                                    f"已補齊 {local_audit_state.get('fixed_circles_authors', 0)} 個社團繪師・"
                                    f"回補 {local_audit_state['fixed_authors']} 本書作者"
                                )
                            if len(resolved_chunk) >= 10:
                                _flush_p2_chunk()
                            time.sleep(0.18)

                        _flush_p2_chunk()
                        logger.success(
                            "DOUJIN",
                            "doujin.circle_backfill.done",
                            f"🎨 階段 2 社團主頁反查完成：掃描 {len(blank_circles)} 個空白社團，補齊 {local_audit_state.get('fixed_circles_authors', 0)} 個社團繪師與連結！",
                        )

                # 階段 3（v4.4.4 / v4.4.5）：簽名書／期間限定 404 同人本缺封面 → 依「去前後綴純書名＋社團作品清單（第 1～3 頁）＋純書名搜尋」三層反查一般版封面！
                with local_audit_lock:
                    should_run_p3 = run_stage3 and (not bool(local_audit_state["stop_requested"]))
                if should_run_p3:
                    from urllib.parse import quote
                    cfg_p3 = load_config()
                    d_set3 = cfg_p3.get("doujin_settings") or {}
                    p3_prefs = list(d_set3.get("hidden_title_prefixes") or [])
                    p3_suffs = list(d_set3.get("hidden_title_suffixes") or [])
                    st_p3 = storage.get_kv("sheet_state") or {}
                    w_cache3 = dict(storage.get_kv("doujin_works_cache") or {})
                    c_id_by_ck: Dict[str, str] = {}
                    for c_cfg in (cfg_p3.get("doujin_circles") or []):
                        ck0 = normalize_doujin_key(c_cfg.get("circle_name") or "")
                        if ck0 and c_cfg.get("melon_circle_id"):
                            c_id_by_ck[ck0] = str(c_cfg["melon_circle_id"]).strip()

                    custom_keys_p3 = set(storage.get_kv("custom_cover_keys") or [])
                    missing_by_circle: Dict[str, List[Dict[str, Any]]] = {}
                    for _lf in ("purchased", "wishlist", "ebook_wishlist"):
                        for r in (st_p3.get(_lf) or []):
                            cir_raw = clean_circle_name(r.get("社團") or "")
                            u_low = str(r.get("連結") or "").lower()
                            if not cir_raw and ("melonbooks" not in u_low and "toranoana" not in u_low and "同人" not in str(r.get("版本") or "")):
                                continue
                            rid3 = str(r.get("系統ID") or "").strip()
                            bk3 = str(r.get("辨識鍵") or "").strip()
                            t3 = str(r.get("書名") or "").strip()
                            isbn3 = normalize_isbn(str(r.get("ISBN") or ""))
                            ckey3 = cover_key_for_book(isbn=isbn3, book_key=bk3, title=t3, record_id=rid3)
                            if not ckey3 or ckey3 in custom_keys_p3 or resolve_local_cover_path(ckey3):
                                continue
                            ck_grp = normalize_doujin_key(cir_raw) if cir_raw else "__nocircle__"
                            missing_by_circle.setdefault(ck_grp, []).append({
                                "circle_name": cir_raw,
                                "ck": ck_grp,
                                "cover_key": ckey3,
                                "record_id": rid3,
                                "book_key": bk3,
                                "isbn": isbn3,
                                "title": t3,
                            })

                    total_missing_books = sum(len(v) for v in missing_by_circle.values())
                    if total_missing_books > 0:
                        base_done3 = int(local_audit_state.get("done") or 0)
                        with local_audit_lock:
                            local_audit_state["total"] = base_done3 + total_missing_books
                            local_audit_state["last_message"] = (
                                f"階段 3/3 簽名書／缺封面同人本反查啟動：共 {len(missing_by_circle)} 個社團・{total_missing_books} 本待補封面..."
                            )
                        logger.info("MEDIA", "doujin.circle_covers.start", f"🖼️ 開始階段 3 社團作品清單反查一般版封面：共 {len(missing_by_circle)} 個社團・{total_missing_books} 本缺封面")

                        # 先索引本機 doujin_works_cache 依社團分組
                        local_w_by_ck: Dict[str, List[Dict[str, Any]]] = {}
                        for wv in w_cache3.values():
                            if isinstance(wv, dict) and wv.get("cover_url"):
                                wck = normalize_doujin_key(wv.get("circle_name") or "")
                                if wck:
                                    local_w_by_ck.setdefault(wck, []).append(wv)

                        hdrs3 = _build_cover_request_headers("https://www.melonbooks.co.jp/", "https://www.melonbooks.co.jp/")
                        hdrs3["Accept"] = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
                        p3_processed = 0
                        p3_recovered = 0
                        p3_cloud_covs: List[Dict[str, Any]] = []
                        p3_new_works: List[Dict[str, Any]] = []

                        for ck_grp, books_in_c in missing_by_circle.items():
                            with local_audit_lock:
                                if local_audit_state["stop_requested"]:
                                    break
                            cname_g = books_in_c[0]["circle_name"]
                            cid_g = c_id_by_ck.get(ck_grp, "")

                            # 第 1 層：先用本機 works_cache + 階段 2 已抓的社團作品比對
                            pool_works: List[Dict[str, Any]] = list(local_w_by_ck.get(ck_grp) or []) + list(fetched_circle_works.get(ck_grp) or [])
                            still_unmatched: List[Dict[str, Any]] = []
                            for b_m in books_in_c:
                                hit = match_clean_title_to_circle_works(b_m["title"], pool_works, prefixes=p3_prefs, suffixes=p3_suffs)
                                if hit and hit.get("cover_url"):
                                    loc_u, res_u = save_cover_from_url_or_page(hit["cover_url"], b_m["cover_key"], overwrite=True)
                                    if loc_u:
                                        p3_recovered += 1
                                        p3_cloud_covs.append({**b_m, "cover_url": res_u or hit["cover_url"]})
                                        p3_processed += 1
                                        continue
                                still_unmatched.append(b_m)

                            # 第 2 層：若仍有缺封面且具社團名，抓該社團哈密瓜作品清單（第 1～3 頁，1 次抓取服務該社團全部書）
                            if still_unmatched and cname_g:
                                if not cid_g:
                                    meta_c = _lookup_melon_circle_meta_py(cname_g, "")
                                    cid_g = str(meta_c.get("melon_circle_id") or "").strip()
                                    if cid_g:
                                        c_id_by_ck[ck_grp] = cid_g
                                    if meta_c.get("works"):
                                        pool_works.extend(meta_c["works"])
                                        p3_new_works.extend([{**w, "circle_name": cname_g, "melon_circle_id": cid_g} for w in meta_c["works"]])

                                if cid_g:
                                    start_pg = 2 if fetched_circle_works.get(ck_grp) else 1
                                    for pg in range(start_pg, 4):
                                        if not still_unmatched:
                                            break
                                        with local_audit_lock:
                                            if local_audit_state["stop_requested"]:
                                                break
                                            local_audit_state["current_title"] = f"[階段3 社團作品封面] {cname_g} (P.{pg})"
                                        try:
                                            rc_p = requests.get(
                                                f"https://www.melonbooks.co.jp/circle/index.php?circle_id={cid_g}&pageno={pg}",
                                                headers=hdrs3,
                                                timeout=12,
                                            )
                                            if rc_p.status_code != 200 or not rc_p.text:
                                                break
                                            pg_works = parse_melon_circle_works_html(rc_p.text)
                                            if not pg_works:
                                                break
                                            pool_works.extend(pg_works)
                                            p3_new_works.extend([{**w, "circle_name": cname_g, "melon_circle_id": cid_g} for w in pg_works])
                                            nxt_unmatched: List[Dict[str, Any]] = []
                                            for b_m in still_unmatched:
                                                hit = match_clean_title_to_circle_works(b_m["title"], pg_works, prefixes=p3_prefs, suffixes=p3_suffs)
                                                if hit and hit.get("cover_url"):
                                                    loc_u, res_u = save_cover_from_url_or_page(hit["cover_url"], b_m["cover_key"], overwrite=True)
                                                    if loc_u:
                                                        p3_recovered += 1
                                                        p3_cloud_covs.append({**b_m, "cover_url": res_u or hit["cover_url"]})
                                                        p3_processed += 1
                                                        continue
                                                nxt_unmatched.append(b_m)
                                            still_unmatched = nxt_unmatched
                                        except Exception:
                                            break
                                        time.sleep(0.16)

                            # 第 3 層：少數超過 3 頁太舊的書，以去前後綴純書名搜哈密瓜一般版
                            for b_m in still_unmatched:
                                with local_audit_lock:
                                    if local_audit_state["stop_requested"]:
                                        break
                                    local_audit_state["current_title"] = f"[階段3 純書名搜封面] {b_m['title']}"
                                core_q, _ = strip_doujin_title_affixes(b_m["title"], prefixes=p3_prefs, suffixes=p3_suffs, strip_all_brackets=True)
                                if core_q and len(core_q) >= 3:
                                    try:
                                        rs_t = requests.get(
                                            f"https://www.melonbooks.co.jp/search/search.php?mode=search&category_id=0&text_type=title&name={quote(core_q[:32])}",
                                            headers=hdrs3,
                                            timeout=12,
                                        )
                                        if rs_t.status_code == 200 and rs_t.text:
                                            s_works = parse_melon_circle_works_html(rs_t.text)
                                            hit_s = match_clean_title_to_circle_works(b_m["title"], s_works, prefixes=p3_prefs, suffixes=p3_suffs)
                                            if hit_s and hit_s.get("cover_url"):
                                                loc_u, res_u = save_cover_from_url_or_page(hit_s["cover_url"], b_m["cover_key"], overwrite=True)
                                                if loc_u:
                                                    p3_recovered += 1
                                                    p3_cloud_covs.append({**b_m, "cover_url": res_u or hit_s["cover_url"]})
                                    except Exception:
                                        pass
                                    time.sleep(0.16)
                                p3_processed += 1

                            with local_audit_lock:
                                local_audit_state["done"] = base_done3 + p3_processed
                                local_audit_state["fixed_covers"] = int(local_audit_state.get("fixed_covers") or 0) + 0
                                local_audit_state["circle_covers_recovered"] = p3_recovered
                                local_audit_state["last_message"] = (
                                    f"階段 3/3 社團作品反查封面 ({p3_processed}/{total_missing_books})："
                                    f"已救回 {p3_recovered} 張簽名／缺圖同人書一般版封面！"
                                )
                            if p3_recovered > 0 and len(p3_cloud_covs) >= 10:
                                _record_and_push_cover_urls(list(p3_cloud_covs), async_push=True)
                                p3_cloud_covs.clear()
                                _bump_local_data_seq()

                        if p3_cloud_covs:
                            _record_and_push_cover_urls(list(p3_cloud_covs), async_push=True)
                        if p3_new_works:
                            try:
                                next_wc, _ = merge_doujin_works_cache(storage.get_kv("doujin_works_cache") or {}, p3_new_works)
                                storage.set_kv("doujin_works_cache", next_wc)
                            except Exception:
                                pass
                        with local_audit_lock:
                            local_audit_state["fixed_covers"] = int(local_audit_state.get("fixed_covers") or 0) + p3_recovered
                        if p3_recovered > 0:
                            _bump_local_data_seq()
                        logger.success(
                            "MEDIA",
                            "doujin.circle_covers.done",
                            f"🖼️ 階段 3 社團作品清單反查封面完成：掃描 {total_missing_books} 本缺圖同人書，成功救回 {p3_recovered} 張一般版無遮罩封面並同步至手機索引！",
                        )
            finally:
                stopped = False
                with local_audit_lock:
                    stopped = bool(local_audit_state["stop_requested"])
                    local_audit_state["running"] = False
                    local_audit_state["finished_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    local_audit_state["current_title"] = ""
                    msg_done = (
                        f"{'⏹️ 已手動暫停' if stopped else '✅ 背景校正全部完成'}（耗時 {time.monotonic() - t_start:.1f}s）："
                        f"已掃描 {local_audit_state['done']}/{local_audit_state['total']} 項，"
                        f"更新 {local_audit_state['updated']} 本（商業社歸位 {local_audit_state['fixed_commercial']}、"
                        f"去作品數 {local_audit_state.get('cleaned_suffix', 0)}、移出誤登社團 {local_audit_state['removed_circles']}、"
                        f"反查補社團繪師 {local_audit_state.get('fixed_circles_authors', 0)} 個、補書作者 {local_audit_state['fixed_authors']} 本、"
                        f"無遮罩封面 {local_audit_state['fixed_covers']} 張、失敗 {local_audit_state['failed']}）"
                    )
                    local_audit_state["last_message"] = msg_done
                logger.success("DOUJIN", "doujin.local_audit.done", msg_done)
                _flush_pending_doujin_circles_sync(wait=False)
                if sync_engine.has_pending():
                    job_manager.submit(
                        kind="sync_flush_bg",
                        label="同人校正後推送雲端",
                        fn=lambda _h: sync_engine.flush_now(),
                        lock_key="sync_flush_bg",
                        module="SYNC",
                    )

        job_manager.submit(
            kind="doujin_local_audit",
            label="同人本機背景校正",
            fn=lambda _h: _audit_worker(),
            lock_key="doujin_local_audit",
            module="DOUJIN",
        )
        with local_audit_lock:
            snap = dict(local_audit_state)
        return jsonify({"ok": True, "started": True, "mode": audit_mode, "sweep": sweep_res, "audit": snap})

    @app.route("/api/doujin/purge_cancelled", methods=["POST"])
    def api_doujin_purge_cancelled():
        """
        v4.1.1：比對哈密瓜／虎之穴購買紀錄頁中已取消（キャンセル）的商品是否先前已被誤匯入書單：
        - check_only=True：僅回報命中的已匯入取消書清單（0 破壞唯讀），並自動跳過同頁仍有有效訂單的 product_id。
        - check_only=False：先寫入本機「♻️ 操作還原中心」完整 23 欄快照，再透過單次批次指紋刪除從試算表與本機快取精準剔除！
        """
        data = request.get_json(force=True) or {}
        items = data.get("items") or []
        check_only = bool(data.get("check_only", True))
        valid_pids = {str(x).strip() for x in (data.get("valid_product_ids") or []) if str(x).strip()}
        if not isinstance(items, list) or not items:
            return jsonify({"ok": True, "matched_count": 0, "matched": [], "deleted": 0})

        def _norm_t(s: str) -> str:
            return re.sub(r"[\s　\-－_~～!！?？:：()（）\[\]【】「」『』/／・.。、,，]+", "", unicodedata.normalize("NFKC", str(s or "")).lower())

        want_pids: set = set()
        want_title_pairs: List[tuple] = []
        for raw in items[:150]:
            if not isinstance(raw, dict):
                continue
            url = str(raw.get("url") or "").strip()
            st_k, url_pid = extract_product_id_from_url(url)
            pid = str(raw.get("product_id") or url_pid or "").strip()
            if pid and pid in valid_pids:
                continue
            store_raw = str(raw.get("store") or "").lower()
            if not st_k:
                if "melon" in store_raw or "哈密瓜" in store_raw:
                    st_k = "melonbooks"
                elif "tora" in store_raw or "虎" in store_raw:
                    st_k = "toranoana"
            if pid:
                want_pids.add((st_k, pid))
            nt = _norm_t(str(raw.get("title") or ""))
            nc = _norm_t(str(raw.get("circle_name") or raw.get("circle") or ""))
            if nt:
                want_title_pairs.append((st_k, nt, nc))

        state = storage.get_kv("sheet_state") or {}
        matched_entries: List[Dict[str, Any]] = []
        matched_indices: Dict[str, List[int]] = {"purchased": [], "wishlist": [], "ebook_wishlist": []}

        for sheet_type, list_field in (("purchased", "purchased"), ("physical", "wishlist"), ("ebook", "ebook_wishlist")):
            rows = state.get(list_field) or []
            for idx, r in enumerate(rows):
                r_url = str(r.get("連結") or "").strip()
                r_st, r_pid = extract_product_id_from_url(r_url)
                if r_pid and r_pid in valid_pids:
                    continue
                is_hit = False
                if r_pid and ((r_st, r_pid) in want_pids or ("", r_pid) in want_pids):
                    is_hit = True
                else:
                    r_nt = _norm_t(str(r.get("書名") or ""))
                    r_store = str(r.get("書店來源") or "").lower()
                    r_nc = _norm_t(str(r.get("社團") or r.get("出版社") or ""))
                    for st_k, nt, nc in want_title_pairs:
                        if not r_nt or r_nt != nt:
                            continue
                        store_ok = (
                            (not st_k)
                            or (st_k == "melonbooks" and ("melon" in r_store or "哈密瓜" in r_store or "melonbooks" in r_url.lower()))
                            or (st_k == "toranoana" and ("tora" in r_store or "虎" in r_store or "toranoana" in r_url.lower()))
                        )
                        if store_ok and (not nc or not r_nc or nc == r_nc):
                            is_hit = True
                            break
                if is_hit:
                    matched_indices[list_field].append(idx)
                    matched_entries.append({
                        "sheet_type": sheet_type,
                        "list_field": list_field,
                        "row_index": idx,
                        "row_num": int(r.get("_row") or 0),
                        "record_id": str(r.get("系統ID") or "").strip(),
                        "book_key": str(r.get("辨識鍵") or r.get("書名") or "").strip(),
                        "title": str(r.get("書名") or "").strip(),
                        "circle": str(r.get("社團") or r.get("出版社") or "").strip(),
                        "isbn": normalize_isbn(str(r.get("ISBN") or "")),
                        "orig_date": str(r.get("購買日期" if sheet_type == "purchased" else "出版日") or "").strip(),
                        "orig_price": r.get("優惠價", ""),
                        "orig_note": str(r.get("備註") or "").strip(),
                        "url": r_url,
                        "_row_snap": dict(r),
                    })

        public_matched = [
            {k: v for k, v in m.items() if k not in ("_row_snap", "list_field", "row_index")}
            for m in matched_entries
        ]
        if check_only or not matched_entries:
            return jsonify({
                "ok": True,
                "matched_count": len(public_matched),
                "matched": public_matched,
                "deleted": 0,
            })
        gas = get_gas()
        use_lf_purge = _can_use_local_first(state, explicit=bool(data.get("local_first"))) and all(
            bool(m.get("record_id")) for m in matched_entries
        )
        if not use_lf_purge:
            ok_f, err_f = _ensure_outbox_flushed_for_heavy_op("剔除同人取消訂單書籍")
            if not ok_f:
                return jsonify({"ok": False, "pending_flush_failed": True, "error": err_f}), 409
            del_payload = [
                {
                    "sheet_type": m["sheet_type"],
                    "record_id": m["record_id"],
                    "book_key": m["book_key"],
                    "title": m["title"],
                    "isbn": m["isbn"],
                    "row_num": m["row_num"],
                    "orig_date": m["orig_date"],
                    "orig_price": m["orig_price"],
                    "orig_note": m["orig_note"],
                    "single_only": True,
                }
                for m in matched_entries
            ]
            if gas.is_configured():
                try:
                    res = gas.batch_delete_books(del_payload)
                    if isinstance(res, dict) and res.get("revision"):
                        state["revision"] = res["revision"]
                except GasClientError as exc:
                    logger.error("DOUJIN", "doujin.purge_cancelled.fail", f"剔除已匯入取消書失敗：{exc}")
                    return jsonify({"ok": False, "error": str(exc)}), 400

        # 立即更新本機快取並寫入「操作還原中心」完整快照（可一鍵救回）
        for list_field, idxs in matched_indices.items():
            if not idxs:
                continue
            drop_set = set(idxs)
            state[list_field] = [r for i, r in enumerate(state.get(list_field) or []) if i not in drop_set]
        _save_sheet_state_with_meta(state)
        undo_rec = _push_undo_snapshot(
            op_type="delete",
            label="🗑️ 剔除同人取消訂單書籍",
            summary="、".join(f"《{m['title']}》" for m in matched_entries[:5]) + (f" 等 {len(matched_entries)} 本" if len(matched_entries) > 5 else ""),
            restore_rows=[{"sheet_type": m["sheet_type"], "row": m["_row_snap"]} for m in matched_entries],
        )
        if use_lf_purge:
            for m in matched_entries:
                sync_engine.enqueue({
                    "op": "delete",
                    "sheet_type": m["sheet_type"],
                    "record_id": m["record_id"],
                    "book_key": m["book_key"],
                    "title": m["title"],
                    "orig_title": m["title"],
                    "orig_isbn": m["isbn"],
                    "rollback_row": m["_row_snap"],
                    "single_only": True,
                })
        elif gas.is_configured():
            job_manager.submit(
                kind="sheet_refresh_post_purge",
                label="剔除同人取消書後重讀雲端狀態",
                fn=lambda _h: refresh_sheet_state_safe(),
                lock_key="sheet_refresh_safe",
                module="SYNC",
            )
        logger.warn(
            "DOUJIN",
            "doujin.purge_cancelled.local" if use_lf_purge else "doujin.purge_cancelled.done",
            f"{'⚡ 本機秒剔除' if use_lf_purge else '已精準剔除'} {len(matched_entries)} 筆誤匯入之同人取消訂單書籍（還原點：{undo_rec['id']}）",
        )
        return jsonify({
            "ok": True,
            "local_first": use_lf_purge,
            "matched_count": len(public_matched),
            "deleted": len(matched_entries),
            "undo_id": undo_rec["id"],
            "matched": public_matched,
            "sync_status": sync_engine.get_status(),
        })

    @app.route("/api/doujin/crawl_queue", methods=["GET"])
    def api_doujin_crawl_queue():
        """
        v4.13.0 白名單背景新刊偵測佇列：
        - 嚴格僅針對明確開啟 `notify_new_releases=True` 的社團排入背景偵測！
        - 未開啟新刊通知的社團絕不會由瀏覽器插件在背景發送任何請求。
        - 支援自訂巡檢間隔天數（bg_crawl_interval_days）與新刊認定期間（new_release_window_days）。
        """
        cfg = load_config()
        d_settings = cfg.get("doujin_settings") or {}
        circles = [c for c in (cfg.get("doujin_circles") or []) if isinstance(c, dict) and bool(c.get("notify_new_releases", False))]
        interval_days = max(1, min(30, int(d_settings.get("bg_crawl_interval_days") or 1)))
        now_dt = datetime.now()
        tasks: List[Dict[str, Any]] = []
        sorted_c = sorted(circles, key=lambda x: str(x.get("last_crawled_at") or ""))
        for c in sorted_c[:30]:
            last_c = str(c.get("last_crawled_at") or "").strip()
            if last_c:
                try:
                    last_dt = datetime.strptime(last_c[:10], "%Y-%m-%d")
                    if (now_dt - last_dt).days < interval_days:
                        continue
                except Exception:
                    if last_c.startswith(now_dt.strftime("%Y-%m-%d")):
                        continue
            if c.get("melon_circle_id"):
                tasks.append({
                    "kind": "melon_circle",
                    "store": "melonbooks",
                    "circle_name": c.get("circle_name", ""),
                    "circle_id": c["melon_circle_id"],
                    "url": f"https://www.melonbooks.co.jp/circle/index.php?circle_id={c['melon_circle_id']}",
                })
            if c.get("tora_circle_id"):
                tasks.append({
                    "kind": "tora_circle",
                    "store": "toranoana",
                    "circle_name": c.get("circle_name", ""),
                    "circle_id": c["tora_circle_id"],
                    "url": f"https://ec.toranoana.jp/tora_r/ec/cot/circle/{c['tora_circle_id']}/all/",
                })
        return jsonify({
            "ok": True,
            "enabled": bool(d_settings.get("bg_crawl_enabled", False)),
            "keepalive_enabled": bool(d_settings.get("keepalive_enabled", True)),
            "interval_sec": int(d_settings.get("bg_crawl_interval_sec") or 90),
            "idle_sec": int(d_settings.get("bg_crawl_idle_sec") or 300),
            "interval_days": interval_days,
            "window_days": int(d_settings.get("new_release_window_days") or 60),
            "whitelisted_circles_count": len(circles),
            "store_auth": storage.get_kv("doujin_store_auth") or {},
            "tasks": tasks[:25],
        })

    # ==================== v4.13.0 同人社團獨立分頁同步・創作者↔社團關聯・一鍵互換・全表重查與遷移精靈 ====================

    @app.route("/api/doujin/circles/sync_sheet", methods=["POST"])
    def api_doujin_circles_sync_sheet():
        """手動或自動雙向同步 Google 試算表公開分頁「同人社團」與本機 config.json。"""
        data = request.get_json(silent=True) or {}
        direction = str(data.get("direction") or "both").strip().lower()
        gas = get_gas()
        if not gas.is_configured():
            return jsonify({"ok": False, "error": "尚未設定 Google Apps Script 網址"}), 400
        cfg = load_config()
        local_circles = list(cfg.get("doujin_circles") or [])
        state = storage.get_kv("sheet_state") or {}
        comm_ov = list(cfg.get("commercial_imprint_overrides") or [])

        # 可選：從書單 T 社團 補入尚未登錄的新社團（預設全部 notify_new_releases=False）
        if bool(data.get("include_discovered_from_sheet", False)):
            cat = build_doujin_catalog(
                state,
                circles_cfg=local_circles,
                works_cache=storage.get_kv("doujin_works_cache") or {},
                doujin_settings=cfg.get("doujin_settings") or {},
                commercial_overrides=comm_ov,
            )
            discovered = []
            for c in (cat.get("circles") or []):
                if c.get("from_sheet_only"):
                    discovered.append({
                        "circle_name": c["circle_name"],
                        "authors": c.get("authors") or [],
                        "notify_new_releases": False,
                        "watch_signature": True,
                        "note": c.get("note") or "",
                    })
            if discovered:
                local_circles, _, _ = merge_doujin_circle_records(local_circles, discovered)

        try:
            if direction in ("pull", "both"):
                cloud_res = gas.get_doujin_circles()
                cloud_list = cloud_res.get("circles") if isinstance(cloud_res, dict) else []
                if isinstance(cloud_list, list) and cloud_list:
                    local_circles, _, _ = merge_doujin_circle_records(
                        local_circles,
                        cloud_list,
                        prefer_incoming_flags=True,
                    )
            saved = save_config({"doujin_circles": local_circles})
            push_res: Dict[str, Any] = {}
            if direction in ("push", "both"):
                push_res = gas.sync_doujin_circles(saved.get("doujin_circles") or [])
                try:
                    gas.save_settings_backup(export_portable_rules(saved))
                except Exception:
                    pass
            logger.success("DOUJIN", "doujin.circles.sync_sheet", f"已同步「同人社團」試算表分頁（共 {len(saved.get('doujin_circles') or [])} 個社團）")
            return jsonify({
                "ok": True,
                "total_circles": len(saved.get("doujin_circles") or []),
                "doujin_circles": saved.get("doujin_circles") or [],
                "sheet_result": push_res,
            })
        except GasClientError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 500
        except Exception as exc:
            logger.error("DOUJIN", "doujin.circles.sync_sheet.error", f"同步同人社團分頁失敗：{type(exc).__name__}: {exc}")
            return jsonify({"ok": False, "error": f"同步同人社團失敗（{type(exc).__name__}）：{exc}"}), 500

    @app.route("/api/doujin/creators_overview", methods=["GET"])
    def api_doujin_creators_overview():
        """v4.13.0：回傳「✍️ 創作者關聯總覽（繪師／作者）」與自動偵測的潛在商業↔同人關聯建議。"""
        cfg = load_config()
        state = storage.get_kv("sheet_state") or {}
        overview = build_creators_overview(state, cfg.get("doujin_circles") or [])
        return jsonify({"ok": True, **overview})

    @app.route("/api/doujin/apply_link", methods=["POST"])
    def api_doujin_apply_link():
        """v4.13.0：一鍵將指定繪師／作者（或商業筆名別名）關聯至目標同人社團，並同步至試算表。"""
        data = request.get_json(force=True) or {}
        circle_id = str(data.get("circle_id") or "").strip()
        circle_name = str(data.get("circle_name") or "").strip()
        creator_name = str(data.get("creator_name") or "").strip()
        if not creator_name or not (circle_id or circle_name):
            return jsonify({"ok": False, "error": "請指定目標同人社團與繪師／作者名稱"}), 400
        cfg = load_config()
        circles = list(cfg.get("doujin_circles") or [])
        hit = None
        for c in circles:
            if (circle_id and c.get("id") == circle_id) or (circle_name and normalize_doujin_key(c.get("circle_name")) == normalize_doujin_key(circle_name)):
                hit = c
                break
        if hit is None:
            new_c = sanitize_circle_entry({
                "circle_name": circle_name,
                "authors": [creator_name],
                "notify_new_releases": False,
            })
            if not new_c:
                return jsonify({"ok": False, "error": "社團名稱無效"}), 400
            circles.append(new_c)
            hit = new_c
        else:
            hit["authors"] = split_author_names(list(hit.get("authors") or []) + [creator_name])
        saved = save_config({"doujin_circles": circles})
        _schedule_doujin_circles_sheet_sync(
            immediate=True,
            reason=f"建立創作者關聯 {creator_name} ↔ {hit['circle_name']}",
        )
        logger.success("DOUJIN", "doujin.apply_link", f"已建立關聯：「{creator_name}」↔ 同人社團《{hit['circle_name']}》")
        return jsonify({"ok": True, "circle": hit, "doujin_circles": saved.get("doujin_circles") or []})

    @app.route("/api/books/swap_creator_role", methods=["POST"])
    def api_books_swap_creator_role():
        """
        v4.13.0：列表中一鍵切換「作者 ⇄ 繪師」快速修正（支援單筆與批次）：
        - mode = "swap"（作者與繪師互換）
        - mode = "to_illustrator"（將作者移入繪師、作者留空）
        - mode = "to_author"（將繪師移入作者、繪師留空）
        """
        data = request.get_json(force=True) or {}
        mode = str(data.get("mode") or "swap").strip().lower()
        if mode not in ("swap", "to_illustrator", "to_author"):
            return jsonify({"ok": False, "error": f"不支援的切換模式：{mode}"}), 400
        sheet_type = str(data.get("sheet_type") or "purchased").strip().lower()
        if sheet_type not in ("physical", "ebook", "purchased"):
            return jsonify({"ok": False, "error": f"無效的分頁類型：{sheet_type}"}), 400
        items = data.get("items")
        if not isinstance(items, list):
            items = [data]

        state = storage.get_kv("sheet_state") or {}
        list_key = "purchased" if sheet_type == "purchased" else ("ebook_wishlist" if sheet_type == "ebook" else "wishlist")
        rows = state.get(list_key) or []
        gas_items: List[Dict[str, Any]] = []
        changed_summary: List[Dict[str, Any]] = []

        for it in items:
            if not isinstance(it, dict):
                continue
            rid = str(it.get("record_id") or "").strip()
            bk = str(it.get("book_key") or "").strip()
            ot = str(it.get("orig_title") or it.get("title") or "").strip()
            oi = normalize_isbn(str(it.get("orig_isbn") or it.get("isbn") or ""))
            matched = None
            for r in rows:
                if (
                    (rid and str(r.get("系統ID") or "").strip() == rid)
                    or (bk and str(r.get("辨識鍵") or r.get("書名") or "").strip() == bk)
                    or (oi and normalize_isbn(str(r.get("ISBN") or "")) == oi)
                    or (ot and str(r.get("書名") or "").strip() == ot)
                ):
                    matched = r
                    break
            if not matched:
                continue
            cur_au = str(matched.get("作者") or "").strip()
            cur_il = str(matched.get("繪師") or "").strip()
            if mode == "swap":
                new_au, new_il = cur_il, cur_au
            elif mode == "to_illustrator":
                if not cur_au:
                    continue
                new_au = ""
                new_il = " / ".join(split_author_names([cur_il, cur_au])) if cur_il else cur_au
            else:  # to_author
                if not cur_il:
                    continue
                new_il = ""
                new_au = " / ".join(split_author_names([cur_au, cur_il])) if cur_au else cur_il
            if new_au == cur_au and new_il == cur_il:
                continue
            matched["作者"] = new_au
            matched["繪師"] = new_il
            final_rid = rid or str(matched.get("系統ID") or "").strip()
            final_bk = bk or str(matched.get("辨識鍵") or matched.get("書名") or "").strip()
            final_title = str(matched.get("書名") or ot).strip()
            gas_items.append({
                "sheet_type": sheet_type,
                "record_id": final_rid,
                "book_key": final_bk,
                "orig_title": final_title,
                "orig_isbn": normalize_isbn(str(matched.get("ISBN") or oi)),
                "updates": {"author": new_au, "illustrator": new_il},
            })
            changed_summary.append({"title": final_title, "author": new_au, "illustrator": new_il})

        if not gas_items:
            return jsonify({"ok": True, "updated": 0, "message": "所選書籍無可切換的作者／繪師資料"})

        _save_sheet_state_with_meta(state)
        cfg = load_config()
        use_lf = bool((cfg.get("local_first") or {}).get("enabled", True))
        gas = get_gas()
        if use_lf and gas.is_configured():
            for gi in gas_items:
                sync_engine.enqueue({
                    "op": "update",
                    "sheet_type": gi["sheet_type"],
                    "record_id": gi["record_id"],
                    "book_key": gi["book_key"],
                    "orig_title": gi["orig_title"],
                    "orig_isbn": gi["orig_isbn"],
                    "updates": gi["updates"],
                })
            logger.success("BOOKS", "books.swap_creator_role.local", f"⚡ 已一鍵切換 {len(gas_items)} 本書的作者／繪師角色（{mode}）")
            return jsonify({"ok": True, "local_first": True, "updated": len(gas_items), "items": changed_summary, "sync_status": sync_engine.get_status()})
        if gas.is_configured():
            try:
                res = gas.batch_update_books(gas_items)
                logger.success("BOOKS", "books.swap_creator_role", f"已同步切換 {len(gas_items)} 本書的作者／繪師角色（{mode}）")
                return jsonify({"ok": True, "updated": len(gas_items), "items": changed_summary, "result": res})
            except GasClientError as exc:
                return jsonify({"ok": False, "error": str(exc)}), 500
        return jsonify({"ok": True, "updated": len(gas_items), "items": changed_summary})

    @app.route("/api/migration/creator_audit/start", methods=["POST"])
    def api_migration_creator_audit_start():
        """
        v5.0.3 進階工具：作者／繪師批次重查與互換校對精靈（100% 經由統一 JobManager 與 /api/jobs/* 控制）：
        - sheets: ["purchased", "physical", "ebook"]
        - mode: "all_requery" | "missing_illustrator" | "rules_and_doujin_only"
        不直接覆寫試算表，完成後透過 GET /api/jobs/<job_id> 回傳逐筆對照清單，確認後再送 commit！
        """
        data = request.get_json(silent=True) or {}
        raw_sheets = data.get("sheets") or ["purchased", "physical", "ebook"]
        valid_sheets = [s for s in raw_sheets if s in ("purchased", "physical", "ebook")]
        if not valid_sheets:
            return jsonify({"ok": False, "error": "請至少勾選一個分頁"}), 400
        mode = str(data.get("mode") or "all_requery").strip().lower()
        if mode not in ("all_requery", "missing_illustrator", "rules_and_doujin_only"):
            mode = "all_requery"
        series_dedup = bool(data.get("series_dedup", True))

        def _worker(handle) -> Dict[str, Any]:
            handle.update(
                done=0,
                total=0,
                message="正在掃描書單並建立同系列去重分組...",
                meta={
                    "mode": mode,
                    "current_title": "正在掃描書單並建立同系列去重分組...",
                    "queried_online": 0,
                    "reused_series": 0,
                    "changed_count": 0,
                },
            )
            cfg = load_config()
            phys_pubs, _, _ = _routing_cfg(cfg)
            state = storage.get_kv("sheet_state") or {}
            scrapers = load_external_scrapers(cfg.get("enabled_scrapers")) if mode != "rules_and_doujin_only" else []
            sheet_map = (("purchased", "purchased", "已購買"), ("physical", "wishlist", "實體待購"), ("ebook", "ebook_wishlist", "電子待購"))

            all_targets: List[Dict[str, Any]] = []
            for st_code, state_key, st_lbl in sheet_map:
                if st_code not in valid_sheets:
                    continue
                for r in (state.get(state_key) or []):
                    if not isinstance(r, dict):
                        continue
                    title = str(r.get("書名") or "").strip()
                    if not title:
                        continue
                    is_dj = is_row_doujin_book(r)
                    cur_au = str(r.get("作者") or "").strip()
                    cur_il = str(r.get("繪師") or "").strip()
                    if mode == "missing_illustrator" and cur_il:
                        continue
                    ser_name, ser_key = get_row_series_name(r)
                    all_targets.append({
                        "sheet_type": st_code,
                        "sheet_label": st_lbl,
                        "record_id": str(r.get("系統ID") or "").strip(),
                        "book_key": str(r.get("辨識鍵") or title).strip(),
                        "title": title,
                        "series_name": ser_name,
                        "series_key": ser_key or parse_book_title(title).series_key,
                        "isbn": normalize_isbn(str(r.get("ISBN") or "")),
                        "publisher": str(r.get("出版社") or "").strip(),
                        "url": str(r.get("連結") or "").strip(),
                        "note": str(r.get("備註") or "").strip(),
                        "edition": str(r.get("版本") or "").strip(),
                        "circle": str(r.get("社團") or "").strip(),
                        "is_doujin": is_dj,
                        "orig_author": cur_au,
                        "orig_illustrator": cur_il,
                    })

            handle.update(done=0, total=len(all_targets))

            series_online_cache: Dict[str, Tuple[str, str, str]] = {}
            results: List[Dict[str, Any]] = []
            queried_online = 0
            reused_series = 0
            changed_count = 0
            not_found_details: List[str] = []

            for idx, t in enumerate(all_targets, start=1):
                if handle.should_stop():
                    break
                cur_label = f"[{t['sheet_label']}] {t['title']}"
                handle.update(
                    done=idx - 1,
                    total=len(all_targets),
                    message=cur_label,
                    meta={"current_title": cur_label},
                )

                orig_au = t["orig_author"]
                orig_il = t["orig_illustrator"]
                sug_au = orig_au
                sug_il = orig_il
                reason = "維持原狀"
                status_tag = "unchanged"

                rule_au, rule_il, rule_reason = classify_book_creators(
                    orig_au,
                    orig_il,
                    is_doujin=t["is_doujin"],
                    title=t["title"],
                    note=t["note"],
                    edition=t["edition"],
                )
                if rule_au != orig_au or rule_il != orig_il:
                    sug_au, sug_il = rule_au, rule_il
                    reason = rule_reason
                    status_tag = "doujin_moved" if t["is_doujin"] else "rule_split"

                if (not t["is_doujin"]) and mode in ("all_requery", "missing_illustrator"):
                    need_net = (mode == "all_requery") or (not sug_il)
                    sk = t["series_key"]
                    if need_net and series_dedup and sk and sk in series_online_cache:
                        c_au, c_il, c_src = series_online_cache[sk]
                        if c_au or c_il:
                            if c_au and (mode == "all_requery" or not sug_au):
                                sug_au = c_au
                            if c_il:
                                sug_il = c_il
                            reason = f"同系列繼承（{c_src}）"
                            status_tag = "changed" if (sug_au != orig_au or sug_il != orig_il) else "verified"
                            reused_series += 1
                            need_net = False

                    if need_net:
                        b_probe = BookItem.from_raw(
                            {
                                "title": t["title"],
                                "author": "" if mode == "all_requery" else sug_au,
                                "illustrator": "" if mode == "all_requery" else sug_il,
                                "publisher": t["publisher"],
                                "url": t["url"],
                                "isbn": t["isbn"],
                            },
                            physical_publishers=phys_pubs,
                        )
                        t0 = time.monotonic()
                        enrich_single_book(
                            b_probe,
                            scrapers,
                            storage,
                            use_cache=(mode != "all_requery"),
                            physical_publishers=phys_pubs,
                            require_isbn=False,
                            require_illustrator=True,
                            weights=cfg.get("enrich_weights"),
                            config=cfg,
                        )
                        queried_online += 1
                        q_au, q_il, _ = split_commercial_author_illustrator(b_probe.author, b_probe.illustrator)
                        if q_au or q_il:
                            if q_au:
                                sug_au = q_au
                            if q_il:
                                sug_il = q_il
                            src_lbl = b_probe.store or "書店查核"
                            if sk:
                                series_online_cache[sk] = (q_au, q_il, src_lbl)
                            reason = f"書店重查（{src_lbl}）"
                            status_tag = "changed" if (sug_au != orig_au or sug_il != orig_il) else "verified"
                        else:
                            if sk and (sug_au or sug_il):
                                series_online_cache[sk] = ("", "", "查無更新")
                            if status_tag == "unchanged":
                                status_tag = "not_found"
                                reason = "書店未查得額外繪師資訊"
                                not_found_details.append(f"・《{t['title']}》｜{t['sheet_label']}｜{reason}")
                        if (time.monotonic() - t0) > 0.05:
                            time.sleep(0.12)

                has_diff = (sug_au != orig_au or sug_il != orig_il)
                if has_diff:
                    changed_count += 1
                results.append({
                    "uid": f"{t['sheet_type']}::{t['record_id'] or t['book_key'] or idx}",
                    "sheet_type": t["sheet_type"],
                    "sheet_label": t["sheet_label"],
                    "record_id": t["record_id"],
                    "book_key": t["book_key"],
                    "title": t["title"],
                    "isbn": t["isbn"],
                    "publisher": t["publisher"],
                    "circle": t["circle"],
                    "is_doujin": t["is_doujin"],
                    "orig_author": orig_au,
                    "orig_illustrator": orig_il,
                    "new_author": sug_au,
                    "new_illustrator": sug_il,
                    "changed": has_diff,
                    "status": status_tag,
                    "reason": reason,
                    "selected": has_diff,
                })
                handle.update(
                    done=idx,
                    total=len(all_targets),
                    meta={
                        "current_title": cur_label,
                        "queried_online": queried_online,
                        "reused_series": reused_series,
                        "changed_count": changed_count,
                    },
                )

            storage.set_kv("last_creator_audit_results", results)
            summary_msg = f"掃描 {len(results)} 本（連網 {queried_online}・系列繼承 {reused_series}・建議變動 {changed_count} 本・查無繪師 {len(not_found_details)} 本）"
            handle.update(
                done=len(results),
                total=len(all_targets),
                message=summary_msg,
                meta={
                    "queried_online": queried_online,
                    "reused_series": reused_series,
                    "changed_count": changed_count,
                    "not_found_count": len(not_found_details),
                },
            )
            nf_details = (
                f"【查無額外繪師明細（{len(not_found_details)} 本）】\n" + "\n".join(not_found_details[:100])
            ) if not_found_details else ""
            logger.success("MIGRATION", "migration.creator_audit.done", f"作者／繪師批次重查完成：{summary_msg}", details=nf_details)
            return {
                "results": results,
                "queried_online": queried_online,
                "reused_series": reused_series,
                "changed_count": changed_count,
            }

        sub = job_manager.submit(
            kind="creator_audit",
            label=f"作者／繪師批次重查（{','.join(valid_sheets)}｜{mode}）",
            fn=_worker,
            lock_key="creator_audit",
            module="MIGRATION",
        )
        job_info = sub.get("job") or {}
        return jsonify({
            "ok": True,
            "job_id": job_info.get("job_id", ""),
            "job": job_info,
            "busy": bool(sub.get("busy")),
        })

    @app.route("/api/migration/creator_audit/commit", methods=["POST"])
    def api_migration_creator_audit_commit():
        """v5.0.3 步驟 2：將確認後的「作者／繪師」清單經由統一 CloudWriteGateway 安全批次寫回（留存 undo_snapshots 並同步創作人樞紐）。"""
        data = request.get_json(force=True) or {}
        items = data.get("items") if isinstance(data.get("items"), list) else []
        if not items:
            return jsonify({"ok": False, "error": "請至少勾選一筆要寫回的書籍"}), 400

        state = storage.get_kv("sheet_state") or {}
        gas_items: List[Dict[str, Any]] = []
        revert_updates: List[Dict[str, Any]] = []
        sheet_key_map = {"purchased": "purchased", "physical": "wishlist", "ebook": "ebook_wishlist"}

        for it in items:
            if not isinstance(it, dict):
                continue
            st_code = str(it.get("sheet_type") or "purchased").strip().lower()
            lk = sheet_key_map.get(st_code)
            if not lk:
                continue
            rid = str(it.get("record_id") or "").strip()
            bk = str(it.get("book_key") or "").strip()
            ot = str(it.get("title") or "").strip()
            oi = normalize_isbn(str(it.get("isbn") or ""))
            new_au = str(it.get("new_author") or "").strip()
            new_il = str(it.get("new_illustrator") or "").strip()
            old_au = ""
            old_il = ""

            for r in (state.get(lk) or []):
                if (
                    (rid and str(r.get("系統ID") or "").strip() == rid)
                    or (bk and str(r.get("辨識鍵") or r.get("書名") or "").strip() == bk)
                    or (oi and normalize_isbn(str(r.get("ISBN") or "")) == oi)
                    or (ot and str(r.get("書名") or "").strip() == ot)
                ):
                    old_au = str(r.get("作者") or "").strip()
                    old_il = str(r.get("繪師") or "").strip()
                    r["作者"] = new_au
                    r["繪師"] = new_il
                    break
            gas_items.append({
                "sheet_type": st_code,
                "record_id": rid,
                "book_key": bk,
                "orig_title": ot,
                "orig_isbn": oi,
                "updates": {"author": new_au, "illustrator": new_il},
            })
            revert_updates.append({
                "sheet_type": st_code,
                "record_id": rid,
                "book_key": bk,
                "orig_title": ot,
                "orig_isbn": oi,
                "updates": {"author": old_au, "illustrator": old_il},
            })

        if not gas_items:
            return jsonify({"ok": False, "error": "沒有有效的更新項目"}), 400

        _save_sheet_state_with_meta(state)
        sample_t = "、".join(x["orig_title"] for x in gas_items[:3])
        _push_undo_snapshot(
            op_type="batch_update",
            label=f"🔎 作者／繪師批次校對寫回（{len(gas_items)} 本）",
            summary=sample_t + ("…" if len(gas_items) > 3 else ""),
            revert_updates=revert_updates,
        )
        try:
            from core.db.repositories.collection_repo import CollectionRepository as _CRepoAud
            cfg_now = load_config()
            _CRepoAud().auto_sync_persons_from_library(state, cfg_now.get("doujin_circles") or [])
            _schedule_collection_cloud_sync("creator_audit_commit")
        except Exception:
            pass

        sync_engine.enqueue({
            "op": "batch_patch",
            "sheet_type": "mixed",
            "items": gas_items,
            "orig_title": f"作者／繪師校對 {len(gas_items)} 本",
        })
        gas = get_gas()
        if not gas.is_configured():
            logger.success("MIGRATION", "migration.creator_audit.commit", f"✅ 已本機寫入 {len(gas_items)} 本作者／繪師校對結果（已留存還原點）")
            return jsonify({"ok": True, "updated": len(gas_items), "total_submitted": len(gas_items), "local_only": True})

        try:
            flush_res = sync_engine.flush_once() or {}
            logger.success("MIGRATION", "migration.creator_audit.commit", f"✅ 已透過雲端寫入閘道寫回 {len(gas_items)} 本書的作者／繪師校對結果（已留存還原點並同步創作人樞紐）")
            return jsonify({"ok": True, "updated": len(gas_items), "total_submitted": len(gas_items), "flush": flush_res})
        except Exception as exc:
            logger.error("MIGRATION", "migration.creator_audit.commit.error", f"寫回作者／繪師校對結果失敗：{type(exc).__name__}: {exc}")
            return jsonify({"ok": False, "error": f"寫回失敗（{type(exc).__name__}）：{exc}"}), 500

    # ==================== v4.3.0 BOOK☆WALKER 電子書新書匯入 ＋ [Beta 實驗室] 手機拍照本機辨識 API ====================
    @app.route("/api/books/ingest_ebook_newbooks", methods=["POST"])
    def api_ingest_ebook_newbooks():
        """
        v4.3.0：接收擴充套件由 BOOK☆WALKER 新書／預購頁面同步的電子書清單：
        - 若與現有實體新書命中同書（正規化系列＋集數或書名），自動在既有實體新書卡片標上 `has_ebook_release=True` 與電子書連結／價錢；
        - 未命中實體新書者以獨立 `BOOK☆WALKER` 電子新書卡片併入「🆕 每日新書勾選」，套用完整關注／追蹤／黑名單與防重！
        """
        data = request.get_json(force=True) or {}
        raw_items = data.get("items") if isinstance(data.get("items"), list) else []
        if not raw_items:
            return jsonify({"ok": False, "error": "沒有可同步的電子新書項目"}), 400

        cfg = load_config()
        phys_pubs, ebook_pubs, def_target = _routing_cfg(cfg)
        latest = dict(storage.get_kv("latest_fetch") or {})
        existing = list(latest.get("books") or [])

        def _norm_nb(s: str) -> str:
            return re.sub(r"[\s　\-－_~～!！?？:：()（）\[\]【】「」『』/／・.。、,，]+", "", unicodedata.normalize("NFKC", str(s or "")).lower())

        by_bk: Dict[str, Dict[str, Any]] = {}
        by_norm_title: Dict[str, Dict[str, Any]] = {}
        for eb in existing:
            if not isinstance(eb, dict):
                continue
            bk = str(eb.get("book_key") or "").strip()
            if bk:
                by_bk[bk] = eb
            nt = _norm_nb(str(eb.get("title") or ""))
            if nt:
                by_norm_title[nt] = eb

        today_s = datetime.now().strftime("%Y-%m-%d")
        matched_existing = 0
        added_new = 0
        new_ebook_dicts: List[Dict[str, Any]] = []

        for raw in raw_items[:150]:
            if not isinstance(raw, dict):
                continue
            title = str(raw.get("title") or "").strip()
            if not title:
                continue
            cat = str(raw.get("category") or "輕小說").strip()
            if cat not in ("輕小說", "漫畫"):
                cat = "輕小說"
            badges = [str(x).strip() for x in (raw.get("badges") or []) if str(x).strip()]
            b_item = BookItem.from_raw(
                {
                    "title": title,
                    "author": str(raw.get("author") or "").strip(),
                    "publisher": str(raw.get("publisher") or "").strip(),
                    "publish_date": str(raw.get("publish_date") or today_s).strip()[:10],
                    "list_price": raw.get("list_price"),
                    "sale_price": raw.get("sale_price") if raw.get("sale_price") not in (None, "") else raw.get("list_price"),
                    "store": "BOOK☆WALKER",
                    "url": str(raw.get("url") or "").strip(),
                    "image_url": str(raw.get("image_url") or raw.get("cover_url") or "").strip(),
                    "category": cat,
                    "note": " ".join(badges),
                },
                default_store="BOOK☆WALKER",
                physical_publishers=phys_pubs,
            )
            d = b_item.to_dict()
            d["is_ebook_source"] = True
            d["has_ebook_release"] = True
            d["ebook_store"] = "BOOK☆WALKER"
            d["ebook_url"] = d.get("url") or ""
            d["ebook_price"] = d.get("sale_price") or d.get("list_price") or ""
            d["ebook_badges"] = badges
            d["target_sheet"] = "ebook"

            hit = by_bk.get(d["book_key"]) or by_norm_title.get(_norm_nb(title))
            if hit:
                hit["has_ebook_release"] = True
                hit["ebook_store"] = "BOOK☆WALKER"
                hit["ebook_url"] = d["ebook_url"]
                hit["ebook_price"] = d["ebook_price"]
                if badges:
                    hit["ebook_badges"] = badges
                if not hit.get("image_url") and d.get("image_url"):
                    hit["image_url"] = d["image_url"]
                matched_existing += 1
            else:
                by_bk[d["book_key"]] = d
                by_norm_title[_norm_nb(title)] = d
                new_ebook_dicts.append(d)
                added_new += 1

        combined = existing + new_ebook_dicts
        state = storage.get_kv("sheet_state") or {}
        index = _build_index_for_cfg(cfg, state, storage.get_kv("legacy_data"))
        reannotated = reannotate_book_dicts(combined, index)
        vip_cfg = cfg.get("vip_watch") or {}
        bl_cfg = cfg.get("blacklist") or {}
        series_history_targets = build_series_history_targets(state)
        for r in reannotated:
            if not isinstance(r, dict):
                continue
            if r.get("store") == "BOOK☆WALKER":
                r["target_sheet"] = "ebook"
                r["target_source"] = "ebook_store"
                r["is_ebook_source"] = True
                r["has_ebook_release"] = True
            elif not r.get("target_sheet"):
                tgt, tgt_src = _resolve_book_target(
                    cfg,
                    r.get("publisher", ""),
                    title=r.get("title", ""),
                    series_name=r.get("series_name", ""),
                    series_key=r.get("series_key", ""),
                    history_targets=series_history_targets,
                )
                r["target_sheet"] = tgt
                r["target_source"] = tgt_src
            is_vip, vip_reasons = match_vip_watch(r, vip_cfg)
            is_bl, bl_reasons = match_blacklist(
                r,
                bl_cfg,
                exempt_genre=bool(is_vip or r.get("is_tracked")),
            )
            r["is_vip"] = is_vip
            r["vip_reasons"] = vip_reasons
            r["is_blacklisted"] = is_bl
            r["blacklist_reasons"] = bl_reasons
        latest["books"] = reannotated
        latest["deduped_count"] = len(reannotated)
        latest["raw_count"] = max(int(latest.get("raw_count") or 0), len(reannotated))
        if not latest.get("fetched_at"):
            latest["fetched_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        storage.set_kv("latest_fetch", latest)
        storage.set_kv("bw_ebook_synced_at", datetime.now().strftime("%Y-%m-%d %H:%M"))
        logger.success(
            "FETCH",
            "books.ingest_bw_ebook",
            f"📘 已同步 BOOK☆WALKER 電子新書：新增 {added_new} 本電子新刊、為 {matched_existing} 本現有新書加上「📱 已有電子書」標記",
        )
        return jsonify({
            "ok": True,
            "added": added_new,
            "matched_existing": matched_existing,
            "total_books": len(reannotated),
        })

    @app.route("/api/books/ingest_store_newbooks", methods=["POST"])
    def api_ingest_store_newbooks():
        """
        v4.8.0：接收瀏覽器伴侶擴充套件從博客來（或其他台灣書店）頁面讀取的新書清單，
        直接合併進「🆕 每日新書勾選」並自動執行去重、跨店比價、特別關注／追蹤置頂與已購防重！
        """
        data = request.get_json(force=True) or {}
        store_name = str(data.get("store") or "博客來").strip() or "博客來"
        store_id = str(data.get("store_id") or ("books" if "博客來" in store_name else "store_ext")).strip()
        raw_items = data.get("items") if isinstance(data.get("items"), list) else []
        if not raw_items:
            return jsonify({"ok": False, "error": "沒有可匯入的新書項目"}), 400

        cfg = load_config()
        phys_pubs, ebook_pubs, def_target = _routing_cfg(cfg)
        new_items: List[BookItem] = []
        for raw in raw_items[:400]:
            if not isinstance(raw, dict):
                continue
            title = str(raw.get("title") or "").strip()
            if not title or len(title) < 2:
                continue
            if raw.get("is_ebook") and not data.get("include_ebooks"):
                continue
            bi = BookItem.from_raw(
                {
                    "title": title,
                    "author": str(raw.get("author") or "").strip(),
                    "publisher": normalize_publisher(str(raw.get("publisher") or "").strip()),
                    "publish_date": str(raw.get("publish_date") or "").strip().replace("/", "-")[:10],
                    "list_price": raw.get("list_price"),
                    "sale_price": raw.get("sale_price"),
                    "store": str(raw.get("store") or store_name).strip(),
                    "url": str(raw.get("url") or "").strip().split("?")[0],
                    "image_url": str(raw.get("image_url") or "").strip(),
                    "isbn": normalize_isbn(str(raw.get("isbn") or "")),
                    "category": str(raw.get("category") or "輕小說").strip(),
                    "is_ebook": bool(raw.get("is_ebook")),
                },
                default_store=store_name,
                physical_publishers=phys_pubs,
            )
            bi.target_sheet = classify_purchase_target(bi.publisher, phys_pubs, ebook_pubs, def_target)
            new_items.append(bi)

        if not new_items:
            return jsonify({"ok": False, "error": "篩選後無有效新書資料"}), 400

        latest = dict(storage.get_kv("latest_fetch") or {"fetched_at": "", "books": [], "reports": [], "raw_count": 0})
        existing_items = [BookItem.from_raw(b, physical_publishers=phys_pubs) for b in (latest.get("books") or []) if isinstance(b, dict)]
        before_cnt = len(existing_items)
        merged = deduplicate_books(
            existing_items + new_items,
            store_priority=cfg.get("store_priority"),
            physical_publishers=phys_pubs,
            dedup_priority=cfg.get("dedup_priority"),
        )
        state = storage.get_kv("sheet_state", {}) or {}
        index = _build_index_for_cfg(cfg, state, storage.get_kv("legacy_data"))
        annotated = annotate_new_books(merged, index)
        book_dicts = [b.to_dict() for b in annotated]
        vip_cfg = cfg.get("vip_watch") or {}
        bl_cfg = cfg.get("blacklist") or {}
        series_history_targets = build_series_history_targets(state)
        for r in book_dicts:
            if not isinstance(r, dict):
                continue
            tgt, tgt_src = _resolve_book_target(
                cfg,
                r.get("publisher", ""),
                title=r.get("title", ""),
                series_name=r.get("series_name", ""),
                series_key=r.get("series_key", ""),
                history_targets=series_history_targets,
            )
            if r.get("store") != "BOOK☆WALKER":
                r["target_sheet"] = tgt
                r["target_source"] = tgt_src
            is_vip, vip_reasons = match_vip_watch(r, vip_cfg)
            is_bl, bl_reasons = match_blacklist(
                r,
                bl_cfg,
                exempt_genre=bool(is_vip or r.get("is_tracked")),
            )
            r["is_vip"] = is_vip
            r["vip_reasons"] = vip_reasons
            r["is_blacklisted"] = is_bl
            r["blacklist_reasons"] = bl_reasons
        reannotated = book_dicts

        reps = [r for r in (latest.get("reports") or []) if isinstance(r, dict) and r.get("store_id") not in (store_id, "discord_books" if store_id == "books" else "")]
        reps.append({
            "store_id": store_id,
            "store_name": store_name,
            "status": "ok",
            "count": len(new_items),
            "warning": f"透過瀏覽器套件同步（{datetime.now().strftime('%H:%M')}）",
        })
        if store_id == "books":
            storage.set_kv("ext_books_sync_meta", {
                "count": len(new_items),
                "synced_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            })
        latest["books"] = reannotated
        latest["reports"] = reps
        latest["deduped_count"] = len(reannotated)
        latest["raw_count"] = max(int(latest.get("raw_count") or 0), before_cnt + len(new_items))
        latest["fetched_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        storage.set_kv("latest_fetch", latest)
        _cache_newbook_covers_async(reannotated)

        added_net = max(0, len(reannotated) - before_cnt)
        logger.success(
            "FETCH",
            "books.ingest_store_ext",
            f"🧩 瀏覽器套件已同步「{store_name}」新書 {len(new_items)} 筆（淨新增 {added_net} 本，去重總計 {len(reannotated)} 本）",
        )
        return jsonify({
            "ok": True,
            "store": store_name,
            "received": len(new_items),
            "added": added_net,
            "total_books": len(reannotated),
        })

    @app.route("/api/books/ext_pending_enrich", methods=["GET"])
    def api_books_ext_pending_enrich():
        """
        v4.12.2 / v4.12.3（選項 A ＋ 兩階段先列表後單頁）：
        1. 告知瀏覽器伴侶套件是否需先執行「博客來 4 頁新書列表批發同步」（距離上次列表同步滿 2 小時，或主程式剛抓完新書／Discord 速報），
           先用列表批發合併補齊 Discord 新書，大幅節省逐頁輪詢次數。
        2. 單頁補完採用「選項 A」：僅補齊缺少核心欄位（作者／出版社／出版日／封面／ISBN 任一）的書，不再因僅缺定價 list_price 而發送請求；
           且依「缺基本顯示資訊（作者／出版社／出版日／封面）優先 → 僅缺 ISBN 次之」分層排序。
        """
        limit = max(1, min(30, int(request.args.get("limit", "12") or 12)))
        latest = storage.get_kv("latest_fetch") or {}
        books = list(latest.get("books") or [])
        attempted = dict(storage.get_kv("ext_books_enrich_attempted") or {})
        now_ts = time.time()
        # 24 小時前已嘗試過者自動過期可重試
        attempted = {u: ts for u, ts in attempted.items() if isinstance(ts, (int, float)) and (now_ts - ts) < 86400}

        latest_fetched_at = str(latest.get("fetched_at") or "").strip()
        ext_meta = storage.get_kv("ext_books_sync_meta") or {}
        last_ext_sync_at = str(ext_meta.get("synced_at") or "").strip()
        needs_list_sync = False
        if not last_ext_sync_at:
            needs_list_sync = True
        else:
            try:
                dt_ext = datetime.strptime(last_ext_sync_at[:19], "%Y-%m-%d %H:%M:%S")
                if (datetime.now() - dt_ext).total_seconds() >= 7200:
                    needs_list_sync = True
                elif latest_fetched_at:
                    dt_lat = datetime.strptime(latest_fetched_at[:19], "%Y-%m-%d %H:%M:%S")
                    if dt_lat > dt_ext:
                        needs_list_sync = True
            except Exception:
                needs_list_sync = True

        tier_core: List[Dict[str, Any]] = []
        tier_isbn_only: List[Dict[str, Any]] = []
        seen_urls: set = set()
        for b in books:
            if not isinstance(b, dict):
                continue
            url = str(b.get("url") or "").strip().split("?")[0]
            if not url or "books.com.tw/products/" not in url.lower():
                continue
            if url in seen_urls or url in attempted:
                continue
            is_bkl_src = bool(b.get("from_discord")) or str(b.get("store") or "") == "博客來"
            if not is_bkl_src:
                continue
            missing_isbn = not normalize_isbn(str(b.get("isbn") or ""))
            missing_author = not str(b.get("author") or "").strip()
            missing_pub = not str(b.get("publisher") or "").strip()
            missing_date = not str(b.get("publish_date") or "").strip()
            missing_img = not str(b.get("image_url") or "").strip() or is_placeholder_cover(str(b.get("image_url") or ""))
            missing_core = missing_author or missing_pub or missing_date or missing_img
            # 選項 A：僅於缺少作者／出版社／出版日／封面／ISBN 任一核心欄位時補查（不因僅缺定價 list_price 多發請求）
            if missing_core or missing_isbn:
                seen_urls.add(url)
                entry = {
                    "url": url,
                    "book_key": str(b.get("book_key") or ""),
                    "title": str(b.get("title") or ""),
                    "priority": "core" if missing_core else "isbn_only",
                }
                if missing_core:
                    tier_core.append(entry)
                else:
                    tier_isbn_only.append(entry)

        pending = (tier_core + tier_isbn_only)[:limit]
        return jsonify({
            "ok": True,
            "items": pending,
            "count": len(pending),
            "needs_list_sync": needs_list_sync,
            "latest_fetched_at": latest_fetched_at,
            "last_ext_books_sync_at": last_ext_sync_at,
        })

    @app.route("/api/books/ext_apply_enrich", methods=["POST"])
    def api_books_ext_apply_enrich():
        """v4.12.2：接收瀏覽器伴侶套件從博客來商品頁解析回來的完整詳細書目，就地補全每日新書（含 Discord 速報）並寫入快取。"""
        data = request.get_json(force=True) or {}
        items = data.get("items") if isinstance(data.get("items"), list) else []
        if not items:
            return jsonify({"ok": False, "error": "沒有可補完的書目項目"}), 400

        latest = dict(storage.get_kv("latest_fetch") or {})
        books = list(latest.get("books") or [])
        attempted = dict(storage.get_kv("ext_books_enrich_attempted") or {})
        now_ts = time.time()

        by_url: Dict[str, Dict[str, Any]] = {}
        for it in items:
            if not isinstance(it, dict):
                continue
            u = str(it.get("url") or "").strip().split("?")[0]
            if not u:
                continue
            attempted[u] = now_ts
            if it.get("ok") is False:
                continue
            by_url[u] = it

        enriched_cnt = 0
        updated_books_for_cov: List[Dict[str, Any]] = []
        for b in books:
            if not isinstance(b, dict):
                continue
            u = str(b.get("url") or "").strip().split("?")[0]
            patch = by_url.get(u)
            if not patch:
                continue
            changed = False
            isbn_new = normalize_isbn(str(patch.get("isbn") or ""))
            if isbn_new and not normalize_isbn(str(b.get("isbn") or "")):
                b["isbn"] = isbn_new
                changed = True
            auth_new = str(patch.get("author") or "").strip()
            ill_new = str(patch.get("illustrator") or "").strip()
            if auth_new and not ill_new:
                auth_new, ill_new, _ = split_commercial_author_illustrator(auth_new)
            if auth_new and not str(b.get("author") or "").strip():
                b["author"] = auth_new
                changed = True
            if ill_new and not str(b.get("illustrator") or "").strip():
                b["illustrator"] = ill_new
                changed = True
            pub_new = normalize_publisher(str(patch.get("publisher") or "").strip())
            if pub_new and not str(b.get("publisher") or "").strip():
                b["publisher"] = pub_new
                changed = True
            date_new = str(patch.get("publish_date") or "").strip().replace("/", "-")[:10]
            if re.match(r"^\d{4}-\d{2}-\d{2}$", date_new) and not str(b.get("publish_date") or "").strip():
                b["publish_date"] = date_new
                changed = True
            lp_new = patch.get("list_price")
            if lp_new and not b.get("list_price"):
                try:
                    b["list_price"] = int(float(lp_new))
                    changed = True
                except Exception:
                    pass
            sp_new = patch.get("sale_price")
            if sp_new and not b.get("sale_price"):
                try:
                    b["sale_price"] = int(float(sp_new))
                    changed = True
                except Exception:
                    pass
            img_new = str(patch.get("image_url") or "").strip()
            if img_new and img_new.startswith("http") and (not str(b.get("image_url") or "").strip() or is_placeholder_cover(str(b.get("image_url") or ""))):
                b["image_url"] = img_new
                changed = True
            if changed:
                enriched_cnt += 1
                updated_books_for_cov.append(b)
                bk = str(b.get("book_key") or "").strip()
                if bk:
                    try:
                        storage.set_enrich_cache(bk, {
                            "isbn": b.get("isbn", ""),
                            "author": b.get("author", ""),
                            "publisher": b.get("publisher", ""),
                            "publish_date": b.get("publish_date", ""),
                            "list_price": b.get("list_price") or "",
                            "sale_price": b.get("sale_price") or "",
                            "image_url": b.get("image_url", ""),
                            "url": u,
                            "store": "博客來",
                        }, found=True)
                    except Exception:
                        pass

        storage.set_kv("ext_books_enrich_attempted", attempted)
        if enriched_cnt > 0:
            latest["books"] = books
            storage.set_kv("latest_fetch", latest)
            _cache_newbook_covers_async(updated_books_for_cov)
            logger.success(
                "FETCH",
                "books.ext_enrich.done",
                f"🧩 瀏覽器套件已背景補完 {enriched_cnt} 本博客來／Discord 速報新書詳細資訊（含 ISBN／作者／出版社／封面）",
            )
        return jsonify({"ok": True, "enriched": enriched_cnt, "received": len(items)})

    @app.route("/api/books/ext_match", methods=["POST"])
    def api_books_ext_match():
        """
        v4.8.0：供瀏覽器套件於博客來／誠品線上／金石堂商品頁即時查重：
        以 13 碼 ISBN、辨識鍵與正規化書名＋集數精準比對「已購買／待購買／同系列已收藏集數與書櫃位置」。
        """
        data = request.get_json(force=True) or {}
        raw_title = str(data.get("title") or "").strip()
        raw_isbn = normalize_isbn(str(data.get("isbn") or ""))
        raw_url = str(data.get("url") or "").strip().split("?")[0]
        parsed = parse_book_title(raw_title) if raw_title else None
        q_bk = parsed.book_key if parsed else ""
        q_ser_key = parsed.series_key if parsed else ""
        q_vol_num = parsed.volume_num if parsed else None
        q_norm_title = re.sub(r"[\s　()（）\[\]【】「」『』:：\-－~～·・!！?？,，.。/／]+", "", unicodedata.normalize("NFKC", raw_title).lower())

        state = storage.get_kv("sheet_state") or {}
        cfg = load_config()
        aliases = cfg.get("series_aliases") or {}
        q_ser_canonical = resolve_series_alias(parsed.series_name if parsed else "", aliases) if parsed else ""
        q_ser_can_key = parse_book_title(q_ser_canonical).series_key if q_ser_canonical else q_ser_key

        def _row_matches_exact(r: Dict[str, Any]) -> bool:
            r_isbn = normalize_isbn(str(r.get("ISBN") or ""))
            if raw_isbn and r_isbn and raw_isbn == r_isbn:
                return True
            r_url = str(r.get("連結") or "").strip().split("?")[0]
            if raw_url and r_url and raw_url == r_url:
                return True
            r_title = str(r.get("書名") or "").strip()
            r_bk = str(r.get("辨識鍵") or "").strip()
            if q_bk and r_bk and q_bk == r_bk:
                return True
            rp = parse_book_title(r_title) if r_title else None
            if q_bk and rp and rp.book_key == q_bk:
                return True
            r_nt = re.sub(r"[\s　()（）\[\]【】「」『』:：\-－~～·・!！?？,，.。/／]+", "", unicodedata.normalize("NFKC", r_title).lower())
            if q_norm_title and r_nt and q_norm_title == r_nt:
                return True
            return False

        def _row_same_series(r: Dict[str, Any]) -> bool:
            if not q_ser_can_key:
                return False
            _, r_sk = get_row_series_name(r, aliases)
            return bool(r_sk and r_sk == q_ser_can_key)

        matched_purchased: List[Dict[str, Any]] = []
        matched_wishlist: List[Dict[str, Any]] = []
        series_owned_vols: List[int] = []
        series_owned_cnt = 0
        series_wl_cnt = 0

        for r in (state.get("purchased") or []):
            if not isinstance(r, dict):
                continue
            attrs = extract_row_structured_fields(r)
            if _row_matches_exact(r):
                matched_purchased.append({
                    "title": str(r.get("書名") or ""),
                    "volume": str(r.get("集數") or ""),
                    "edition": str(r.get("版本") or "普通版"),
                    "location": attrs.get("location") or "",
                    "media_type": attrs.get("media_type") or "實體書",
                    "purchased_date": str(r.get("購買日期") or ""),
                    "read_status": attrs.get("read_status") or "",
                })
            if _row_same_series(r):
                series_owned_cnt += 1
                rp = parse_book_title(str(r.get("書名") or ""))
                if rp.volume_num is not None:
                    series_owned_vols.append(int(rp.volume_num))

        for field_key, sheet_lbl, tgt_code in (
            ("wishlist", "待購買清單（實體）", "physical"),
            ("ebook_wishlist", "電子書待購買清單", "ebook"),
        ):
            for r in (state.get(field_key) or []):
                if not isinstance(r, dict):
                    continue
                if _row_matches_exact(r):
                    matched_wishlist.append({
                        "title": str(r.get("書名") or ""),
                        "volume": str(r.get("集數") or ""),
                        "edition": str(r.get("版本") or "普通版"),
                        "sheet": sheet_lbl,
                        "target_sheet": tgt_code,
                    })
                if _row_same_series(r):
                    series_wl_cnt += 1

        vol_range = ""
        if series_owned_vols:
            uniq_v = sorted(set(series_owned_vols))
            vol_range = f"第 {uniq_v[0]} 集" if len(uniq_v) == 1 else f"第 {uniq_v[0]}–{uniq_v[-1]} 集"

        status = "purchased" if matched_purchased else ("wishlist" if matched_wishlist else "none")
        # v4.13.0 雙向提示：若該商業書的繪師／作者已關聯到使用者的同人社團，一併回傳給台灣書店擴充套件顯示！
        c_idx = build_creator_circle_index(cfg.get("doujin_circles") or [])
        linked_circles = find_linked_circles_for_book(
            {"author": str(data.get("author") or ""), "illustrator": str(data.get("illustrator") or "")},
            c_idx,
        )
        return jsonify({
            "ok": True,
            "status": status,
            "matched_purchased": matched_purchased[:5],
            "matched_wishlist": matched_wishlist[:5],
            "linked_circles": linked_circles[:5],
            "series_summary": {
                "series_name": q_ser_canonical or (parsed.series_name if parsed else ""),
                "owned_count": series_owned_cnt,
                "wishlist_count": series_wl_cnt,
                "vol_range": vol_range,
                "volume_num": q_vol_num,
            },
        })

    @app.route("/api/books/ext_quick_add", methods=["POST"])
    def api_books_ext_quick_add():
        """
        v4.8.0：供瀏覽器套件於博客來／誠品線上／金石堂商品頁一鍵加入待購買或標記已購買（Local-First 毫秒寫入＋永久封面入庫）。
        """
        data = request.get_json(force=True) or {}
        dest = str(data.get("destination") or "wishlist_auto").strip().lower()
        title = str(data.get("title") or "").strip()
        if not title:
            return jsonify({"ok": False, "error": "缺少書名"}), 400

        cfg = load_config()
        phys_pubs, ebook_pubs, def_target = _routing_cfg(cfg)
        is_ebook = bool(data.get("is_ebook"))
        pub = normalize_publisher(str(data.get("publisher") or "").strip())
        isbn = normalize_isbn(str(data.get("isbn") or ""))
        img_url = str(data.get("image_url") or "").strip()
        url = str(data.get("url") or "").strip().split("?")[0]
        store = str(data.get("store") or "網路書店").strip()
        today_str = datetime.now().strftime("%Y-%m-%d")

        raw_au_q = str(data.get("author") or "").strip()
        raw_il_q = str(data.get("illustrator") or "").strip()
        au_q, il_q, _ = split_commercial_author_illustrator(raw_au_q, raw_il_q)
        bi = BookItem.from_raw(
            {
                "title": title,
                "author": au_q,
                "illustrator": il_q,
                "publisher": pub,
                "publish_date": str(data.get("publish_date") or "").strip().replace("/", "-")[:10],
                "list_price": data.get("list_price"),
                "sale_price": data.get("sale_price"),
                "store": store,
                "url": url,
                "image_url": img_url,
                "isbn": isbn,
                "category": str(data.get("category") or "").strip(),
                "is_ebook": is_ebook,
                "edition": str(data.get("edition") or "").strip() or None,
            },
            default_store=store,
            physical_publishers=phys_pubs,
        )
        rec_id = generate_record_id()
        cat_code = "novel" if bi.category == "輕小說" else ("manga" if bi.category == "漫畫" else "")
        note_str = update_book_note_tags("", book_category=cat_code) if cat_code else ""
        if dest == "purchased":
            media_type = "電子書" if is_ebook else "實體書"
            target_sheet_code = "purchased"
            list_key = "purchased"
            dest_label = f"已購買清單(新)（{media_type}）"
        else:
            if dest == "wishlist_ebook" or (dest == "wishlist_auto" and is_ebook):
                target_sheet_code = "ebook"
                media_type = "電子書"
                list_key = "ebook_wishlist"
                dest_label = "電子書待購買清單"
            elif dest == "wishlist_physical":
                target_sheet_code = "physical"
                media_type = "實體書"
                list_key = "wishlist"
                dest_label = "待購買清單（實體）"
            else:
                routed = classify_purchase_target(pub, phys_pubs, ebook_pubs, def_target)
                target_sheet_code = "ebook" if routed == "ebook" else "physical"
                media_type = "電子書" if target_sheet_code == "ebook" else "實體書"
                list_key = "ebook_wishlist" if target_sheet_code == "ebook" else "wishlist"
                dest_label = "電子書待購買清單" if target_sheet_code == "ebook" else "待購買清單（實體）"

        ext_flags, _ = resolve_book_flag_updates(existing_row=None, orig_title=bi.title, new_title=bi.title, incoming=data, auto_lock=True)
        row_dict = {
            "已購買": False,
            "購買日期": today_str if target_sheet_code == "purchased" else "",
            "書名": bi.title,
            "集數": bi.volume_label or "",
            "版本": bi.edition or "普通版",
            "作者": bi.author or "",
            "出版社": bi.publisher or "",
            "出版日": bi.publish_date or "",
            "定價": bi.list_price if bi.list_price is not None else "",
            "優惠價": bi.sale_price if bi.sale_price is not None else "",
            "書店來源": bi.store or store,
            "連結": bi.url or url,
            "加入日期": today_str,
            "備註": note_str,
            "載體類型": media_type,
            "閱讀進度": "未看" if target_sheet_code == "purchased" else "",
            "個人評分": "",
            "書櫃位置": "",
            "書況": "",
            "借閱狀態": "",
            "社團": "",
            "ISBN": bi.isbn or "",
            "辨識鍵": bi.book_key,
            "系統ID": rec_id,
            "系列名": bi.series_name or "",
            "簽名書": ext_flags.get("signed_book", ""),
            "完結": ext_flags.get("completed_book", ""),
        }
        gas_payload_book = {
            "title": bi.title,
            "volume_label": bi.volume_label or "",
            "edition": bi.edition or "普通版",
            "author": bi.author or "",
            "publisher": bi.publisher or "",
            "publish_date": bi.publish_date or "",
            "list_price": bi.list_price if bi.list_price is not None else "",
            "sale_price": bi.sale_price if bi.sale_price is not None else "",
            "store": bi.store or store,
            "url": bi.url or url,
            "note": note_str,
            "media_type": media_type,
            "read_status": "未看" if target_sheet_code == "purchased" else "",
            "isbn": bi.isbn or "",
            "book_key": bi.book_key,
            "record_id": rec_id,
            "series_name": bi.series_name or "",
            "signed_book": ext_flags.get("signed_book", ""),
            "completed_book": ext_flags.get("completed_book", ""),
            "target_sheet": target_sheet_code,
            "purchased_date": today_str if target_sheet_code == "purchased" else "",
        }

        state = storage.get_kv("sheet_state") or {}
        if _can_use_local_first(state, explicit=bool(data.get("local_first"))):
            if target_sheet_code == "purchased":
                m_res = _local_merge_purchased_rows(state, [gas_payload_book], today_str)
            else:
                m_res = _local_add_wishlist_rows(state, [gas_payload_book], target_sheet=target_sheet_code, today_str=today_str)
            dup_skipped = (
                int(m_res.get("added") or 0) == 0
                and int(m_res.get("upgraded_dual") or 0) == 0
                and int(m_res.get("skipped") or 0) > 0
            )
            if dup_skipped:
                mt = (m_res.get("matched_titles") or [bi.title])[0]
                logger.info("BOOKS", "books.ext_quick_add.duplicate_skipped", f"🧩 套件一鍵入庫略過重複（{dest_label}）：《{bi.title}》（已有《{mt}》）")
                return jsonify({
                    "ok": True,
                    "local_first": True,
                    "duplicate_skipped": True,
                    "matched_existing_title": mt,
                    "destination": dest_label,
                    "target_sheet": target_sheet_code,
                    "record_id": rec_id,
                    "title": bi.title,
                    "sync_status": sync_engine.get_status(),
                })
            _save_sheet_state_with_meta(state)
            sync_engine.enqueue({
                "op": "upsert",
                "sheet_type": target_sheet_code,
                "target_sheet": target_sheet_code,
                "books": [gas_payload_book],
                "orig_title": bi.title,
            })
            if img_url:
                ckey = cover_key_for_book(isbn=bi.isbn, book_key=bi.book_key, title=bi.title, record_id=rec_id)
                if ckey:
                    def _bg_ext_cov(_h, u=img_url, ck=ckey):
                        loc_u = save_cover_from_url(u, ck, overwrite=False)
                        if loc_u:
                            _bump_local_data_seq()
                    job_manager.submit(
                        kind="cover_fetch_ext_add",
                        label=f"下載套件入庫封面：《{bi.title}》",
                        fn=_bg_ext_cov,
                        module="MEDIA",
                    )
            logger.success("BOOKS", "books.ext_quick_add.local", f"🧩 套件一鍵入庫（{dest_label}）：《{bi.title}》")
            return jsonify({
                "ok": True,
                "local_first": True,
                "duplicate_skipped": False,
                "upgraded_dual": bool(m_res.get("upgraded_dual")),
                "destination": dest_label,
                "target_sheet": target_sheet_code,
                "record_id": rec_id,
                "title": bi.title,
                "sync_status": sync_engine.get_status(),
            })

        try:
            gas = get_gas()
            if target_sheet_code == "purchased":
                res = gas.append_purchased([gas_payload_book])
            else:
                res = gas.append_books([gas_payload_book])
            state.setdefault(list_key, []).append(row_dict)
            if isinstance(res, dict) and res.get("revision"):
                state["revision"] = res["revision"]
            _save_sheet_state_with_meta(state)
            if img_url:
                ckey = cover_key_for_book(isbn=bi.isbn, book_key=bi.book_key, title=bi.title, record_id=rec_id)
                job_manager.submit(
                    kind="cover_fetch_ext_add",
                    label=f"下載封面《{bi.title}》",
                    fn=lambda _h, u=img_url, ck=ckey: save_cover_from_url(u, ck, overwrite=False),
                    module="MEDIA",
                )
            logger.success("BOOKS", "books.ext_quick_add", f"🧩 套件一鍵入庫（{dest_label}）：《{bi.title}》")
            return jsonify({
                "ok": True,
                "destination": dest_label,
                "target_sheet": target_sheet_code,
                "record_id": rec_id,
                "title": bi.title,
            })
        except GasClientError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    # ==================== v4.9.0 輕小說與漫畫書名前後綴：非破壞性隱藏 ＋ 破壞性批次刪除預覽與寫回 ====================
    @app.route("/api/books/affix/settings", methods=["GET", "POST"])
    def api_books_affix_settings():
        """讀取或儲存輕小說／漫畫（商業書）非破壞性前後綴隱藏規則，並自動回傳書庫偵測候選清單。"""
        if request.method == "GET":
            cfg = load_config()
            state = storage.get_kv("sheet_state") or {}
            cs = dict(cfg.get("commercial_affix_settings") or {})
            return jsonify({
                "ok": True,
                "commercial_affix_settings": {
                    "hide_title_affixes_enabled": cs.get("hide_title_affixes_enabled", True) is not False,
                    "hidden_title_prefixes": list(cs.get("hidden_title_prefixes") or []),
                    "hidden_title_suffixes": list(cs.get("hidden_title_suffixes") or []),
                },
                "candidates": detect_commercial_title_affix_candidates(state),
            })

        data = request.get_json(force=True) or {}
        cfg = load_config()
        cs = dict(cfg.get("commercial_affix_settings") or {})
        if "hide_title_affixes_enabled" in data:
            cs["hide_title_affixes_enabled"] = bool(data.get("hide_title_affixes_enabled"))
        if isinstance(data.get("hidden_title_prefixes"), list):
            seen_p = set()
            clean_p = []
            for x in data["hidden_title_prefixes"]:
                s = str(x or "").strip()
                if s and s not in seen_p:
                    seen_p.add(s)
                    clean_p.append(s)
            cs["hidden_title_prefixes"] = clean_p
        if isinstance(data.get("hidden_title_suffixes"), list):
            seen_s = set()
            clean_s = []
            for x in data["hidden_title_suffixes"]:
                s = str(x or "").strip()
                if s and s not in seen_s:
                    seen_s.add(s)
                    clean_s.append(s)
            cs["hidden_title_suffixes"] = clean_s
        saved = save_config({"commercial_affix_settings": cs})
        if get_gas().is_configured():
            sync_engine.enqueue_settings_backup(reason="commercial_affix_settings")
        logger.success(
            "SYSTEM",
            "books.affix.settings",
            f"✂️ 已儲存輕小說／漫畫前後綴隱藏規則（{len(cs.get('hidden_title_prefixes') or [])} 前綴・{len(cs.get('hidden_title_suffixes') or [])} 後綴）",
        )
        return jsonify({
            "ok": True,
            "commercial_affix_settings": saved.get("commercial_affix_settings") or cs,
        })

    @app.route("/api/books/affix/preview_strip", methods=["POST"])
    def api_books_affix_preview_strip():
        """v4.9.0：預覽對輕小說／漫畫執行「破壞性批次刪除前後綴」後的原書名 → 新書名對照清單（100% 唯讀預覽）。"""
        data = request.get_json(force=True) or {}
        sheet_types = data.get("sheet_types")
        if not isinstance(sheet_types, list) or not sheet_types:
            sheet_types = ["purchased", "physical", "ebook"]
        prefixes = [str(x or "").strip() for x in (data.get("prefixes") or []) if str(x or "").strip()]
        suffixes = [str(x or "").strip() for x in (data.get("suffixes") or []) if str(x or "").strip()]
        if not prefixes and not suffixes:
            return jsonify({"ok": False, "error": "請至少輸入或勾選一個要批次刪除的前綴或後綴規則"}), 400
        kw = str(data.get("keyword") or "").strip().lower()

        state = storage.get_kv("sheet_state") or {}
        sec_map = {
            "purchased": ("purchased", "📚 已購買"),
            "physical": ("wishlist", "📦 實體待購"),
            "ebook": ("ebook_wishlist", "📱 電子待購"),
        }
        preview_items: List[Dict[str, Any]] = []
        for st_code in sheet_types:
            if st_code not in sec_map:
                continue
            list_key, sheet_lbl = sec_map[st_code]
            for r in (state.get(list_key) or []):
                if not isinstance(r, dict) or is_row_doujin_book(r):
                    continue
                orig_title = str(r.get("書名") or "").strip()
                if not orig_title:
                    continue
                if kw and kw not in orig_title.lower() and kw not in str(r.get("出版社") or "").lower():
                    continue
                new_title, info = strip_doujin_title_affixes(orig_title, prefixes=prefixes, suffixes=suffixes)
                new_title = str(new_title or "").strip()
                if not new_title or new_title == orig_title:
                    continue
                old_ser = str(r.get("系列名") or "").strip()
                old_auto_ser = parse_book_title(orig_title).series_name or orig_title
                new_auto_ser = parse_book_title(new_title).series_name or new_title
                clean_old_ser = strip_doujin_title_affixes(old_ser, prefixes=prefixes, suffixes=suffixes)[0].strip() if old_ser else ""
                if (
                    not old_ser
                    or old_ser == old_auto_ser
                    or parse_book_title(old_ser).series_key == parse_book_title(old_auto_ser).series_key
                ):
                    target_ser = new_auto_ser
                elif clean_old_ser and clean_old_ser != old_ser:
                    target_ser = clean_old_ser
                else:
                    target_ser = old_ser
                preview_items.append({
                    "sheet_type": st_code,
                    "sheet_label": sheet_lbl,
                    "record_id": str(r.get("系統ID") or "").strip(),
                    "book_key": str(r.get("辨識鍵") or orig_title).strip(),
                    "orig_isbn": normalize_isbn(str(r.get("ISBN") or "")),
                    "orig_title": orig_title,
                    "new_title": new_title,
                    "orig_series": old_ser,
                    "new_series": target_ser,
                    "publisher": str(r.get("出版社") or "").strip(),
                    "stripped_prefixes": info.get("stripped_prefixes") or [],
                    "stripped_suffixes": info.get("stripped_suffixes") or [],
                })
        return jsonify({
            "ok": True,
            "count": len(preview_items),
            "items": preview_items[:500],
            "truncated": len(preview_items) > 500,
        })

    @app.route("/api/books/affix/commit_strip", methods=["POST"])
    def api_books_affix_commit_strip():
        """v4.9.0：正式寫入使用者預覽確認後的「破壞性批次刪除前後綴」改名清單（Local-First 秒寫＋完整留存一鍵還原快照）。"""
        data = request.get_json(force=True) or {}
        items = data.get("items") or []
        if not isinstance(items, list) or not items:
            return jsonify({"ok": False, "error": "請至少勾選一本要變更書名的書籍"}), 400

        state = storage.get_kv("sheet_state") or {}
        pre_rev = int(state.get("revision") or 0)
        sync_series = data.get("sync_series", True) is not False
        sec_key_map = {"purchased": "purchased", "physical": "wishlist", "ebook": "ebook_wishlist"}
        gas_items: List[Dict[str, Any]] = []
        revert_updates: List[Dict[str, Any]] = []

        for it in items:
            if not isinstance(it, dict):
                continue
            st_code = str(it.get("sheet_type") or "purchased").strip().lower()
            if st_code not in sec_key_map:
                continue
            new_title = str(it.get("new_title") or "").strip()
            orig_title = str(it.get("orig_title") or "").strip()
            if not new_title or new_title == orig_title:
                continue
            rid_req = str(it.get("record_id") or "").strip()
            bk = str(it.get("book_key") or "").strip()
            oi = normalize_isbn(str(it.get("orig_isbn") or ""))
            rows = state.get(sec_key_map[st_code]) or []
            matched_row = None
            for r in rows:
                rrid = str(r.get("系統ID") or "").strip()
                rk = str(r.get("辨識鍵") or r.get("書名") or "").strip()
                ri = normalize_isbn(str(r.get("ISBN") or ""))
                rt = str(r.get("書名") or "").strip()
                if (rid_req and rrid == rid_req) or (bk and rk == bk) or (oi and ri == oi) or (orig_title and rt == orig_title):
                    matched_row = r
                    break
            parsed_new = parse_book_title(new_title)
            new_bk = parsed_new.book_key or new_title
            final_rid = rid_req or (str(matched_row.get("系統ID") or "").strip() if matched_row else "")
            updates: Dict[str, Any] = {"title": new_title, "book_key": new_bk}

            old_ser = str(matched_row.get("系列名") or "").strip() if matched_row is not None else ""
            next_ser = old_ser
            if sync_series:
                old_auto_ser = parse_book_title(orig_title).series_name or orig_title
                new_auto_ser = parsed_new.series_name or new_title
                req_ser = str(it.get("new_series") or "").strip()
                if (
                    not old_ser
                    or old_ser == old_auto_ser
                    or parse_book_title(old_ser).series_key == parse_book_title(old_auto_ser).series_key
                ):
                    next_ser = new_auto_ser
                elif req_ser and req_ser != old_ser:
                    next_ser = req_ser
                if next_ser:
                    updates["series_name"] = next_ser

            # v5.0.15：透過統一旗標註冊表自動鎖存完結卷（Z）與親筆簽名書（Y），並完整記入復原快照
            aff_flag_upd, aff_flag_rev = resolve_book_flag_updates(
                existing_row=matched_row,
                orig_title=orig_title,
                new_title=new_title,
                incoming=it,
                auto_lock=True,
                preserve_existing=True,
            )
            updates.update(aff_flag_upd)

            gas_items.append({
                "sheet_type": st_code,
                "record_id": final_rid,
                "book_key": bk,
                "orig_title": orig_title,
                "orig_isbn": oi,
                "updates": updates,
            })
            if matched_row is not None:
                old_t = str(matched_row.get("書名") or orig_title)
                old_bk = str(matched_row.get("辨識鍵") or bk)
                matched_row["書名"] = new_title
                matched_row["辨識鍵"] = new_bk
                rev_u: Dict[str, Any] = {"title": old_t, "book_key": old_bk}
                if sync_series and next_ser:
                    matched_row["系列名"] = next_ser
                    rev_u["series_name"] = old_ser
                for fspec in BOOK_FLAG_FIELDS:
                    fk = str(fspec["key"])
                    if fk in aff_flag_upd:
                        matched_row[str(fspec["sheet_col"])] = aff_flag_upd[fk]
                        rev_u[fk] = aff_flag_rev.get(fk, "")
                revert_updates.append({
                    "sheet_type": st_code,
                    "record_id": final_rid,
                    "book_key": new_bk,
                    "orig_title": new_title,
                    "orig_isbn": oi,
                    "updates": rev_u,
                })

        if not gas_items:
            return jsonify({"ok": False, "error": "沒有可套用的書名變更"}), 400

        def _sync_tracked_after_strip(st_obj: Dict[str, Any]) -> int:
            cfg_now = load_config()
            idx_now = _build_index_for_cfg(cfg_now, st_obj, storage.get_kv("legacy_data"))
            tracked_list = idx_now.get("tracked_list") or []
            today_str_s = datetime.now().strftime("%Y-%m-%d")
            st_obj["tracked"] = [
                {
                    "啟用追蹤": bool(t.get("enabled", True)),
                    "系列名": t.get("series_name") or "",
                    "目前最高集數": t.get("max_volume_label") or "",
                    "追蹤來源": t.get("sources") or "",
                    "待買冊數": int(t.get("wishlist_count") or 0),
                    "已買冊數": int(t.get("bought_count") or 0),
                    "最新更新日": today_str_s,
                    "備註": t.get("note") or "",
                    "已合併舊名稱": t.get("merged_aliases_str") or "",
                }
                for t in tracked_list
            ]
            _save_sheet_state_with_meta(st_obj)
            if get_gas().is_configured():
                sync_engine.enqueue_tracked_series(list(tracked_list), reason="affix_commit_strip")
            return len(tracked_list)

        if _can_use_local_first(state, explicit=bool(data.get("local_first"))):
            _save_sheet_state_with_meta(state)
            tracked_cnt = _sync_tracked_after_strip(state)
            if revert_updates:
                sample = "、".join(x["updates"]["title"] for x in revert_updates[:3])
                _push_undo_snapshot(
                    op_type="batch_update",
                    label=f"✂️ 批次刪除商業書前後綴（{len(revert_updates)} 本）",
                    summary=sample + ("…" if len(revert_updates) > 3 else ""),
                    revert_updates=revert_updates,
                )
            op = sync_engine.enqueue({
                "op": "batch_patch",
                "sheet_type": "mixed",
                "items": gas_items,
                "orig_title": f"批次刪除前後綴 {len(gas_items)} 本",
            })
            logger.success(
                "BOOKS",
                "books.affix.commit_strip.local",
                f"✂️ 本機秒套用商業書前後綴批次刪除：{len(gas_items)} 本（已同步更新系列名並合併追蹤，現有 {tracked_cnt} 個追蹤系列）",
            )
            return jsonify({
                "ok": True,
                "local_first": True,
                "op_id": op["op_id"],
                "updated": len(gas_items),
                "tracked_count": tracked_cnt,
                "sync_status": sync_engine.get_status(),
            })

        try:
            res = get_gas().batch_update_books(gas_items)
            if isinstance(res, dict) and res.get("revision"):
                state["revision"] = res["revision"]
            _save_sheet_state_with_meta(state)
            tracked_cnt = _sync_tracked_after_strip(state)
            if revert_updates:
                sample = "、".join(x["updates"]["title"] for x in revert_updates[:3])
                _push_undo_snapshot(
                    op_type="batch_update",
                    label=f"✂️ 批次刪除商業書前後綴（{len(revert_updates)} 本）",
                    summary=sample + ("…" if len(revert_updates) > 3 else ""),
                    revert_updates=revert_updates,
                )
            _schedule_bg_sheet_refresh()
            logger.success("BOOKS", "books.affix.commit_strip", f"✂️ 批次刪除商業書前後綴完成：{res.get('updated', len(gas_items))} 本（追蹤系列現為 {tracked_cnt} 個）")
            return jsonify({"ok": True, "updated": res.get("updated", len(gas_items)), "tracked_count": tracked_cnt, "result": res})
        except GasClientError as exc:
            reconcile = _reconcile_after_write_error(get_gas(), pre_rev, f"批次刪除商業書前後綴 {len(gas_items)} 本")
            return jsonify({"ok": False, "error": str(exc), "reconcile": reconcile}), 400

    @app.route("/api/sheet/reset_purchased_media", methods=["POST"])
    def api_reset_purchased_media():
        """
        v4.3.1（方案 2.A）：一鍵將「已購買清單(新)」中所有非 BOOK☆WALKER 來源（且不含 [電子書] 備註）
        的既有藏書重設為「實體書」，待後續匯入 BOOK☆WALKER 時再自動升級標記「實體+電子」雙版本。
        支援 preview_only=True 預覽影響筆數；正式執行前自動保存「♻️ 操作還原中心」快照。
        """
        data = request.get_json(silent=True) or {}
        preview_only = bool(data.get("preview_only", False))
        preserve_bw = bool(data.get("preserve_bookwalker", True))

        state = storage.get_kv("sheet_state") or {}
        pur_rows = list(state.get("purchased") or [])

        def _is_preserved_ebook_row(r: Dict[str, Any]) -> bool:
            if not preserve_bw:
                return False
            st_s = str(r.get("書店來源") or "").lower()
            url_s = str(r.get("連結") or "").lower()
            note_s = str(r.get("備註") or "")
            return ("bookwalker" in st_s) or ("bookwalker" in url_s) or ("[電子書]" in note_s)

        will_reset_rows: List[Dict[str, Any]] = []
        preserved_cnt = 0
        already_phys_cnt = 0
        for r in pur_rows:
            if not isinstance(r, dict):
                continue
            if _is_preserved_ebook_row(r):
                preserved_cnt += 1
                continue
            cur_mt = str(r.get("載體類型") or "").strip()
            if cur_mt == "實體書":
                already_phys_cnt += 1
            else:
                will_reset_rows.append(r)

        if preview_only:
            return jsonify({
                "ok": True,
                "preview": True,
                "total": len(pur_rows),
                "will_reset": len(will_reset_rows),
                "already_physical": already_phys_cnt,
                "will_preserve_bw": preserved_cnt,
            })
        ok_f, err_f = _ensure_outbox_flushed_for_heavy_op("一鍵重設已購書為實體書")
        if not ok_f:
            return jsonify({"ok": False, "pending_flush_failed": True, "error": err_f}), 409
        state = storage.get_kv("sheet_state") or {}
        pur_rows = list(state.get("purchased") or [])

        # 執行前自動留存「♻️ 操作還原中心」快照（紀錄本次所有被改動列的原始載體類型，可 1 鍵還原）
        undo_id = ""
        if will_reset_rows:
            try:
                undo_rec = _push_undo_snapshot(
                    op_type="edit",
                    label="📦 一鍵重設既有已購書為實體書",
                    summary=f"調整 {len(will_reset_rows)} 本為實體書（保留 BW／手動電子 {preserved_cnt} 本）",
                    revert_updates=[
                        {
                            "sheet_type": "purchased",
                            "row_num": int(r.get("_row") or 0),
                            "record_id": str(r.get("系統ID") or ""),
                            "book_key": str(r.get("辨識鍵") or r.get("書名") or ""),
                            "orig_title": str(r.get("書名") or ""),
                            "orig_isbn": str(r.get("ISBN") or ""),
                            "updates": {"media_type": str(r.get("載體類型") or "電子書")},
                        }
                        for r in will_reset_rows[:1200]
                    ],
                )
                undo_id = str((undo_rec or {}).get("id") or "")
            except Exception:
                undo_id = ""

        gas = get_gas()
        cloud_res: Dict[str, Any] = {}
        if gas.is_configured():
            try:
                cloud_res = gas.reset_purchased_media(preserve_bookwalker=preserve_bw)
                if isinstance(cloud_res, dict) and cloud_res.get("revision"):
                    state["revision"] = cloud_res["revision"]
            except GasClientError as exc:
                logger.error("BOOKS", "sheet.reset_purchased_media.fail", f"重設已購載體為實體書失敗：{exc}")
                return jsonify({"ok": False, "error": str(exc)}), 400

        # 立即更新本機快取
        local_updated = 0
        for r in pur_rows:
            if not isinstance(r, dict):
                continue
            if _is_preserved_ebook_row(r):
                continue
            if str(r.get("載體類型") or "").strip() != "實體書":
                r["載體類型"] = "實體書"
                local_updated += 1
        state["purchased"] = pur_rows
        storage.set_kv("sheet_state", state)

        updated_final = int(cloud_res.get("updated", local_updated)) if cloud_res else local_updated
        logger.success(
            "BOOKS",
            "sheet.reset_purchased_media",
            f"📦 已一鍵將 {updated_final} 本既有已購書重設為「實體書」（保留 BW／手動電子 {preserved_cnt} 本；還原點 {undo_id or '無'}）",
        )
        return jsonify({
            "ok": True,
            "updated": updated_final,
            "preserved": preserved_cnt,
            "total": len(pur_rows),
            "undo_id": undo_id,
            "revision": state.get("revision"),
        })

    def _get_beta_photo_cfg() -> Dict[str, Any]:
        cfg = load_config()
        bp = dict(cfg.get("beta_photo") or {})
        if bp.get("enabled") and not str(bp.get("access_token") or "").strip():
            bp["access_token"] = uuid.uuid4().hex[:12]
            save_config({"beta_photo": bp})
        return bp

    def _is_beta_photo_authorized() -> bool:
        # 本機 127.0.0.1 直接放行；區網來源必須帶正確 access_token
        ra = str(request.remote_addr or "")
        if ra in ("127.0.0.1", "::1", "localhost"):
            return True
        bp = _get_beta_photo_cfg()
        tok = str(bp.get("access_token") or "").strip()
        got = str(request.args.get("token") or request.headers.get("X-BT-Photo-Token") or (request.form.get("token") if request.form else "") or "").strip()
        return bool(tok and got and got == tok)

    @app.route("/mobile-photo", methods=["GET"])
    def page_beta_mobile_photo():
        """v4.3.0 [Beta 實驗室] 輕量手機拍照上傳頁（僅於開啟 Beta 開關且通過安全碼驗證時開放）。"""
        bp = _get_beta_photo_cfg()
        if not bp.get("enabled"):
            return Response("<h3>BookTracker Beta 拍照辨識功能尚未開啟</h3><p>請至電腦端「⚙️ 設定 → 🧪 Beta 實驗室功能」啟用後再試。</p>", status=403, mimetype="text/html; charset=utf-8")
        if not _is_beta_photo_authorized():
            return Response("<h3>存取碼無效</h3><p>請重新掃描電腦端顯示的最新 QR Code。</p>", status=403, mimetype="text/html; charset=utf-8")
        tok = str(bp.get("access_token") or "")
        html_doc = f"""<!DOCTYPE html>
<html lang="zh-Hant"><head><meta charset="UTF-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>📸 BookTracker Beta 手機拍照辨識</title>
<style>
body{{margin:0;padding:14px;background:#0f172a;color:#f8fafc;font-family:-apple-system,"Microsoft JhengHei",sans-serif;}}
.card{{background:#1e293b;border:1px solid #334155;border-radius:12px;padding:12px;margin-bottom:12px;}}
.btn{{display:inline-flex;align-items:center;justify-content:center;gap:6px;padding:10px 14px;border-radius:10px;border:none;background:#2563eb;color:#fff;font-weight:800;font-size:15px;width:100%;cursor:pointer;}}
.btn.g{{background:#16a34a;}} .btn.s{{background:#334155;font-size:13px;padding:7px 10px;width:auto;}}
.cand{{padding:8px;border-radius:8px;border:1px solid #475569;background:#0b1220;margin-top:6px;}}
.muted{{color:#94a3b8;font-size:12px;}}
</style></head><body>
<h2 style="margin:0 0 8px;">📸 BookTracker 拍照找書 <span style="font-size:12px;background:#7c3aed;padding:2px 8px;border-radius:99px;">Beta</span></h2>
<div class="card">
  <div class="muted" style="margin-bottom:8px;">拍書籍封面或封底條碼，自動壓縮傳給本機電腦多層辨識並查出候選書目（也可在電腦端一次勾選確認）。</div>
  <label class="btn">📷 拍照／從相簿選書本照片<input id="cam-in" type="file" accept="image/*" capture="environment" multiple style="display:none"/></label>
  <div id="up-st" style="margin-top:8px;font-size:13px;color:#fde68a;"></div>
</div>
<div id="q-list"></div>
<script>
const TOK={json.dumps(tok)};
async function compressFile(file){{
  return new Promise((res,rej)=>{{
    const img=new Image(); const u=URL.createObjectURL(file);
    img.onload=()=>{{
      URL.revokeObjectURL(u);
      const maxW=1024; let w=img.width,h=img.height;
      if(w>maxW){{h=Math.round(h*(maxW/w));w=maxW;}}
      const c=document.createElement("canvas"); c.width=w; c.height=h;
      c.getContext("2d").drawImage(img,0,0,w,h);
      c.toBlob(b=>b?res(b):rej(new Error("壓縮失敗")),"image/jpeg",0.84);
    }};
    img.onerror=()=>rej(new Error("讀圖失敗")); img.src=u;
  }});
}}
document.getElementById("cam-in").addEventListener("change",async(e)=>{{
  const files=[...(e.target.files||[])]; e.target.value="";
  const st=document.getElementById("up-st");
  for(let i=0;i<files.length;i++){{
    st.textContent=`⏳ 上傳與辨識第 ${{i+1}}/${{files.length}} 張照片中...`;
    try{{
      const blob=await compressFile(files[i]);
      const fd=new FormData(); fd.append("file",blob,"book.jpg"); fd.append("token",TOK);
      const r=await fetch("/api/beta/photo/upload?token="+encodeURIComponent(TOK),{{method:"POST",body:fd}});
      const d=await r.json();
      if(!r.ok||!d.ok) throw new Error(d.error||"上傳失敗");
      st.textContent=`✅ 第 ${{i+1}} 張辨識完成（命中 ${{(d.item.candidates||[]).length}} 筆候選書）`;
      await loadQ();
    }}catch(err){{ st.textContent="❌ "+err.message; }}
  }}
}});
async function loadQ(){{
  const r=await fetch("/api/beta/photo/queue?token="+encodeURIComponent(TOK));
  const d=await r.json(); if(!d.ok) return;
  const box=document.getElementById("q-list");
  const pending=(d.items||[]).filter(x=>x.status!=="confirmed");
  if(!pending.length){{ box.innerHTML='<div class="card muted">目前無待確認照片。</div>'; return; }}
  box.innerHTML=pending.map(it=>`<div class="card">
    <div style="display:flex;gap:10px;">
      <img src="/api/beta/photo/image/${{it.id}}?token=${{encodeURIComponent(TOK)}}" style="width:64px;height:90px;object-fit:cover;border-radius:6px;"/>
      <div style="flex:1;min-width:0;">
        <div style="font-weight:800;font-size:13px;color:#93c5fd;">引擎：${{(it.engines_used||[]).join(" + ")||"未辨識出文字"}}</div>
        <div class="muted">關鍵字：${{(it.queries||[]).join(" / ")||it.isbn||"（請於電腦端手動補搜）"}}</div>
      </div>
    </div>
    ${{(it.candidates||[]).slice(0,3).map((c,ci)=>`<div class="cand">
      <div style="font-weight:700;font-size:13px;">${{c.title||""}}</div>
      <div class="muted">${{c.publisher||""}}｜${{c.author||""}}｜$${{c.sale_price||c.list_price||""}}</div>
      <div style="display:flex;gap:6px;margin-top:6px;">
        <button class="btn g s" onclick="confirmIt('${{it.id}}',${{ci}},'purchased')">✅ 收入已購買</button>
        <button class="btn s" onclick="confirmIt('${{it.id}}',${{ci}},'physical')">📦 實體待購</button>
        <button class="btn s" onclick="confirmIt('${{it.id}}',${{ci}},'ebook')">📱 電子待購</button>
      </div>
    </div>`).join("")||'<div class="muted" style="margin-top:6px;">查無候選書，請在電腦端工作台微調關鍵字。</div>'}}
  </div>`).join("");
}}
window.confirmIt=async(id,ci,dest)=>{{
  const r=await fetch("/api/beta/photo/confirm?token="+encodeURIComponent(TOK),{{method:"POST",headers:{{"Content-Type":"application/json"}},body:JSON.stringify({{id,candidate_index:ci,destination:dest,use_photo_as_cover:true}})}});
  const d=await r.json(); alert(d.ok?"✅ 已寫入書單並保存實拍封面！":"❌ "+(d.error||"失敗")); loadQ();
}};
loadQ();
</script></body></html>"""
        return Response(html_doc, mimetype="text/html; charset=utf-8")

    @app.route("/api/beta/photo/status", methods=["GET"])
    def api_beta_photo_status():
        cfg = load_config()
        bp = _get_beta_photo_cfg()
        port = int(cfg.get("port") or 8765)
        lan_ip = get_lan_ipv4()
        tok = str(bp.get("access_token") or "")
        mobile_url = f"http://{lan_ip}:{port}/mobile-photo?token={tok}" if bp.get("enabled") else ""
        local_url = f"http://127.0.0.1:{port}/mobile-photo?token={tok}" if bp.get("enabled") else ""
        q = list(storage.get_kv("beta_photo_queue") or [])
        pending_cnt = sum(1 for x in q if x.get("status") != "confirmed")
        return jsonify({
            "ok": True,
            "enabled": bool(bp.get("enabled", False)),
            "lan_enabled": bool(bp.get("lan_enabled", False)),
            "has_gemini_key": bool(str(bp.get("gemini_api_key") or "").strip()),
            "ocr_lang": str(bp.get("ocr_lang") or "zh-Hant"),
            "lan_ip": lan_ip,
            "port": port,
            "access_token": tok if bp.get("enabled") else "",
            "mobile_url": mobile_url,
            "mobile_upload_url": mobile_url,
            "local_upload_url": local_url,
            "queue_count": pending_cnt,
            "pending_count": pending_cnt,
            "total_count": len(q),
        })

    @app.route("/api/beta/photo/upload", methods=["POST"])
    def api_beta_photo_upload():
        bp = _get_beta_photo_cfg()
        if not bp.get("enabled"):
            return jsonify({"ok": False, "error": "Beta 拍照辨識功能尚未開啟"}), 403
        if not _is_beta_photo_authorized():
            return jsonify({"ok": False, "error": "存取碼無效"}), 403

        raw_bytes = b""
        mime_t = "image/jpeg"
        if request.content_type and "multipart/form-data" in request.content_type.lower():
            f = request.files.get("file")
            if f:
                raw_bytes = f.read()
                mime_t = f.mimetype or "image/jpeg"
        else:
            data = request.get_json(silent=True) or {}
            b64 = str(data.get("image_base64") or "").strip()
            if "," in b64:
                b64 = b64.split(",", 1)[1]
            if b64:
                try:
                    raw_bytes = base64.b64decode(b64)
                except Exception:
                    return jsonify({"ok": False, "error": "圖片 Base64 格式錯誤"}), 400
        if not raw_bytes or len(raw_bytes) < 100:
            return jsonify({"ok": False, "error": "未收到有效圖片資料"}), 400

        inbox_dir = get_data_dir() / "photo_inbox"
        inbox_dir.mkdir(parents=True, exist_ok=True)
        pid = uuid.uuid4().hex[:10]
        img_path = inbox_dir / f"{pid}.jpg"
        img_path.write_bytes(raw_bytes)

        rec = recognize_book_photo(
            img_path,
            raw_bytes,
            gemini_api_key=str(bp.get("gemini_api_key") or ""),
            ocr_lang=str(bp.get("ocr_lang") or "zh-Hant"),
            mime_type=mime_t,
        )
        cfg = load_config()
        candidates: List[Dict[str, Any]] = []
        seen_t = set()
        if rec.get("isbn"):
            r_isbn = lookup_barcode_online(rec["isbn"], rec["isbn"], cfg, compare_all=True)
            for c in (r_isbn.get("candidates") or []):
                t = str(c.get("title") or "").strip()
                if t and t not in seen_t:
                    seen_t.add(t)
                    candidates.append(c)
        if not candidates:
            for q in (rec.get("queries") or [])[:2]:
                r_q = lookup_barcode_online(q, rec.get("isbn", ""), cfg, compare_all=True)
                for c in (r_q.get("candidates") or []):
                    t = str(c.get("title") or "").strip()
                    if t and t not in seen_t:
                        seen_t.add(t)
                        candidates.append(c)
                if len(candidates) >= 6:
                    break
        # 若 Gemini 有直接辨識出書目但書店查不到（例如同人誌），補一張 AI 辨識候選卡
        ai_m = rec.get("ai_meta") or {}
        if ai_m.get("title") and ai_m["title"] not in seen_t:
            candidates.insert(0, {
                "title": ai_m.get("title", ""),
                "volume_label": ai_m.get("volume_label", ""),
                "author": ai_m.get("author", ""),
                "publisher": ai_m.get("publisher") or ai_m.get("circle") or "",
                "circle": ai_m.get("circle", ""),
                "isbn": ai_m.get("isbn", ""),
                "store": "Gemini Vision 辨識",
                "image_url": "",
                "url": "",
            })

        entry = {
            "id": pid,
            "uploaded_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "status": "pending",
            "isbn": rec.get("isbn", ""),
            "queries": rec.get("queries") or [],
            "ocr_text": rec.get("ocr_text", ""),
            "engines_used": rec.get("engines_used") or [],
            "candidates": candidates[:8],
        }
        q_list = list(storage.get_kv("beta_photo_queue") or [])
        q_list.insert(0, entry)
        storage.set_kv("beta_photo_queue", q_list[:30])
        logger.info("SYSTEM", "beta.photo.upload", f"📸 收到拍照辨識上傳（{pid}）：引擎 {', '.join(entry['engines_used']) or '無'}，命中 {len(entry['candidates'])} 筆候選")
        return jsonify({"ok": True, "item": entry})

    @app.route("/api/beta/photo/queue", methods=["GET"])
    def api_beta_photo_queue():
        bp = _get_beta_photo_cfg()
        if not bp.get("enabled"):
            return jsonify({"ok": False, "error": "Beta 拍照辨識功能尚未開啟"}), 403
        if not _is_beta_photo_authorized():
            return jsonify({"ok": False, "error": "存取碼無效"}), 403
        return jsonify({"ok": True, "items": list(storage.get_kv("beta_photo_queue") or [])})

    @app.route("/api/beta/photo/image/<pid>", methods=["GET"])
    def api_beta_photo_image(pid: str):
        if not re.match(r"^[A-Za-z0-9_\-]{4,32}$", str(pid or "")):
            return Response(status=404)
        if not _is_beta_photo_authorized():
            return Response(status=403)
        p = get_data_dir() / "photo_inbox" / f"{pid}.jpg"
        if not p.exists():
            return Response(status=404)
        return send_file(str(p), mimetype="image/jpeg")

    @app.route("/api/beta/photo/confirm", methods=["POST"])
    def api_beta_photo_confirm():
        bp = _get_beta_photo_cfg()
        if not bp.get("enabled"):
            return jsonify({"ok": False, "error": "Beta 拍照辨識功能尚未開啟"}), 403
        if not _is_beta_photo_authorized():
            return jsonify({"ok": False, "error": "存取碼無效"}), 403
        data = request.get_json(force=True) or {}
        pid = str(data.get("id") or "").strip()
        dest = str(data.get("destination") or "purchased").strip().lower()
        use_photo_cover = bool(data.get("use_photo_as_cover", False))
        q_list = list(storage.get_kv("beta_photo_queue") or [])
        item = next((x for x in q_list if x.get("id") == pid), None)
        if not item:
            return jsonify({"ok": False, "error": "找不到該筆拍照紀錄"}), 404
        cand = data.get("book")
        if not isinstance(cand, dict):
            ci = int(data.get("candidate_index") or 0)
            cands = item.get("candidates") or []
            if ci < 0 or ci >= len(cands):
                return jsonify({"ok": False, "error": "無效的候選書索引"}), 400
            cand = cands[ci]
        title = str(cand.get("title") or "").strip()
        if not title:
            return jsonify({"ok": False, "error": "書名不可為空"}), 400

        cfg = load_config()
        phys_pubs = cfg.get("physical_publishers") or ["東立"]
        rec_id = generate_record_id()
        b_obj = BookItem.from_raw(
            {
                "title": title,
                "author": cand.get("author", ""),
                "publisher": cand.get("publisher", ""),
                "publish_date": cand.get("publish_date", ""),
                "list_price": cand.get("list_price", ""),
                "sale_price": cand.get("sale_price", ""),
                "isbn": cand.get("isbn") or item.get("isbn", ""),
                "store": cand.get("store") or "拍照辨識",
                "url": cand.get("url", ""),
                "image_url": cand.get("image_url", ""),
            },
            default_store="拍照辨識",
            physical_publishers=phys_pubs,
        ).to_dict()
        b_obj["record_id"] = rec_id
        b_obj["circle"] = str(cand.get("circle") or "").strip()
        is_pur_dest = dest in ("purchased", "purchased_physical", "purchased_ebook")
        is_eb_dest = dest in ("ebook", "purchased_ebook")
        b_obj["media_type"] = "電子書" if is_eb_dest else "實體書"
        b_obj["purchased_date"] = datetime.now().strftime("%Y-%m-%d")

        gas = get_gas()
        state_cur = storage.get_kv("sheet_state") or {}
        if gas.is_configured():
            if _can_use_local_first(state_cur):
                today_s = datetime.now().strftime("%Y-%m-%d")
                if is_pur_dest:
                    _local_merge_purchased_rows(state_cur, [b_obj], today_s)
                    op_st = "purchased"
                else:
                    tgt = "ebook" if is_eb_dest else ("physical" if dest == "physical" else "auto")
                    _local_add_wishlist_rows(state_cur, [b_obj], target_sheet=tgt, today_str=today_s)
                    op_st = tgt
                _save_sheet_state_with_meta(state_cur)
                sync_engine.enqueue({
                    "op": "upsert",
                    "sheet_type": op_st,
                    "target_sheet": op_st,
                    "book": b_obj,
                    "books": [b_obj],
                    "record_id": rec_id,
                    "orig_title": title,
                })
            else:
                try:
                    if is_pur_dest:
                        gas.merge_purchased([b_obj])
                    else:
                        tgt = "ebook" if is_eb_dest else ("physical" if dest == "physical" else "auto")
                        gas.add_books([b_obj], target_sheet=tgt)
                    _schedule_bg_sheet_refresh()
                except GasClientError as exc:
                    return jsonify({"ok": False, "error": str(exc)}), 400

        # 若勾選「用這張實拍圖存成永久封面」
        local_cov = ""
        if use_photo_cover:
            p_img = get_data_dir() / "photo_inbox" / f"{pid}.jpg"
            if p_img.exists():
                ckey = cover_key_for_book(isbn=b_obj.get("isbn", ""), book_key=b_obj.get("book_key", ""), title=title, record_id=rec_id)
                if ckey:
                    saved_p = save_cover_bytes(p_img.read_bytes(), ckey, max_width=360, quality=84, overwrite=True)
                    if saved_p:
                        local_cov = f"/api/covers/{ckey}.webp?v={int(saved_p.stat().st_mtime)}"
                        custom_keys = list(storage.get_kv("custom_cover_keys") or [])
                        if ckey not in custom_keys:
                            custom_keys.append(ckey)
                            storage.set_kv("custom_cover_keys", custom_keys)

        q_next = [x for x in q_list if x.get("id") != pid]
        storage.set_kv("beta_photo_queue", q_next)
        logger.success("SYSTEM", "beta.photo.confirm", f"📸 已確認拍照辨識書目《{title}》寫入 {dest}")
        return jsonify({"ok": True, "title": title, "destination": dest, "local_cover_url": local_cov, "saved_cover": local_cov})

    @app.route("/api/beta/photo/delete", methods=["POST"])
    def api_beta_photo_delete():
        data = request.get_json(force=True) or {}
        pid = str(data.get("id") or "").strip()
        q_list = [x for x in (storage.get_kv("beta_photo_queue") or []) if x.get("id") != pid]
        storage.set_kv("beta_photo_queue", q_list)
        p = get_data_dir() / "photo_inbox" / f"{pid}.jpg"
        if p.exists():
            try:
                p.unlink()
            except OSError:
                pass
        return jsonify({"ok": True, "remaining": len(q_list)})

    @app.route("/api/calendar/ics", methods=["GET", "POST"])
    def api_calendar_ics():
        """v4.0.0：產生 RFC 5545 `.ics` 行事曆檔（支援單本點擊匯出或縮小範圍／自訂勾選批次匯出）。"""
        if request.method == "POST":
            data = request.get_json(force=True) or {}
            books = data.get("books") or []
            cal_name = str(data.get("calendar_name") or "BookTracker 新書發售行事曆")
            fname = str(data.get("filename") or "BookTracker_新書發售.ics")
        else:
            title = str(request.args.get("title") or "").strip()
            dt = str(request.args.get("date") or "").strip()
            books = [{
                "title": title,
                "publish_date": dt,
                "publisher": request.args.get("publisher") or "",
                "edition": request.args.get("edition") or "",
                "sale_price": request.args.get("price") or "",
                "url": request.args.get("url") or "",
                "note": request.args.get("note") or "",
            }] if (title and dt) else []
            cal_name = f"BookTracker - {title}" if title else "BookTracker 新書發售行事曆"
            fname = "BookTracker_單本發售.ics"
        ics_text = build_books_ics(books, calendar_name=cal_name)
        safe_fname = re.sub(r"[^A-Za-z0-9._-]+", "_", fname) or "BookTracker_release.ics"
        return Response(
            ics_text.encode("utf-8"),
            mimetype="text/calendar; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{safe_fname}"'},
        )

    @app.route("/api/drip/status", methods=["GET"])
    def api_drip_status():
        cfg = load_config()
        return jsonify({
            "ok": True,
            "drip": dict(drip_status),
            "config": cfg.get("drip_backfill") or {},
            "vault": get_vault_stats(),
        })

    @app.route("/api/drip/run_now", methods=["POST"])
    def api_drip_run_now():
        data = request.get_json(silent=True) or {}
        max_n = int(data.get("max_books") or 0)
        unlimited = bool(data.get("unlimited", False))
        mode = str(data.get("mode") or ("fast_covers" if unlimited else "drip")).strip().lower()
        ignore_cd = bool(data.get("ignore_cooldown", False))
        if local_audit_state.get("running"):
            return jsonify({
                "ok": False,
                "busy": True,
                "error": "同人背景校正／反查封面正在執行中，請稍候完成或先暫停再啟動商業書補封面",
            }), 409
        if drip_status.get("running"):
            return jsonify({"ok": False, "busy": True, "error": "商業書補封面正在背景執行中，請稍候完成或先按暫停"}), 409
        job_manager.submit(
            kind="drip_backfill",
            label=("高速商業書補封面" if unlimited else "商業書滴灌補封面"),
            fn=lambda _h: run_daily_drip_backfill(
                force=True,
                max_override=max_n,
                unlimited=unlimited,
                mode=mode,
                ignore_cooldown=ignore_cd,
            ),
            lock_key="drip_backfill",
            module="MEDIA",
        )
        msg = (
            "⚡ 已啟動 4 執行緒高速商業書補封面（無上限・自動略過同人本與手動鎖定封面・每 10 張即時刷新書架）"
            if unlimited
            else "🐢 已於背景啟動本輪商業書滴灌補舊書（4 執行緒並發・自動略過同人本與手動鎖定封面）"
        )
        return jsonify({"ok": True, "started": True, "unlimited": unlimited, "mode": mode, "message": msg})

    @app.route("/api/drip/stop", methods=["POST"])
    def api_drip_stop():
        with drip_lock:
            if not drip_status.get("running"):
                return jsonify({"ok": True, "running": False, "message": "目前沒有執行中的商業書補封面作業"})
            drip_status["stop_requested"] = True
        return jsonify({"ok": True, "stopping": True, "message": "⏹️ 已送出暫停請求，目前處理中的書完成後將自動存檔並停止"})

    @app.route("/api/gas_code", methods=["GET"])
    def api_gas_code():
        # 優先讀外部 gas/Code.gs，再讀內建 bundle
        for base in (get_app_root(), get_bundle_root()):
            p = base / "gas" / "Code.gs"
            if p.exists():
                return jsonify({"ok": True, "code": p.read_text(encoding="utf-8")})
        return jsonify({"ok": False, "error": "找不到 gas/Code.gs"}), 404

    app.run_fetch_books = run_fetch_books  # type: ignore[attr-defined]
    app.run_daily_drip_backfill = run_daily_drip_backfill  # type: ignore[attr-defined]
    app.run_jp_cover_upgrade_patrol = run_jp_cover_upgrade_patrol  # type: ignore[attr-defined]
    app.run_startup_schema_cloud_sync = run_startup_schema_cloud_sync  # type: ignore[attr-defined]
    app.run_orphan_cover_reconcile = run_orphan_cover_reconcile  # type: ignore[attr-defined]
    app.sync_engine = sync_engine  # type: ignore[attr-defined]
    app.flush_doujin_circles_sync = _flush_pending_doujin_circles_sync  # type: ignore[attr-defined]
    app.check_release_countdown = check_and_dispatch_release_countdown  # type: ignore[attr-defined]
    app.scheduler = scheduler  # type: ignore[attr-defined]
    app.action_logger = logger  # type: ignore[attr-defined]
    app.barcode_scanner = barcode_scanner  # type: ignore[attr-defined]
    return app


def _check_existing_instance(port: int) -> bool:
    """偵測本機是否已有 BookTracker 正在該 Port 運行（單一實例防呆）。"""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/config", timeout=1.2) as r:
            return r.status == 200
    except Exception:
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description="BookTracker 追書小幫手")
    parser.add_argument("--fetch-only", action="store_true", help="僅抓取最新書單並存檔（適合 Windows 每日排程）")
    parser.add_argument("--no-browser", action="store_true", help="啟動伺服器但不自動開啟瀏覽器")
    parser.add_argument("--no-tray", action="store_true", help="不啟動 Windows 系統匣常駐圖示")
    parser.add_argument("--port", type=int, default=0, help="指定本機連接埠")
    args = parser.parse_args()

    cfg = load_config()
    port = args.port or int(cfg.get("port") or 8765)
    url = f"http://127.0.0.1:{port}"

    # 單一實例防呆：若已經開著 BookTracker，直接幫使用者開網頁並優雅退出，不再閃退！
    if not args.fetch_only and _check_existing_instance(port):
        if not args.no_browser:
            webbrowser.open(url)
        return

    app = create_app()
    logger = app.action_logger  # type: ignore[attr-defined]

    if args.fetch_only:
        logger.info("SYSTEM", "app.fetch_only.start", "以 Windows 排程靜默模式（--fetch-only）啟動抓書")
        res = app.scheduler.run_fetch_exclusive("win_task")  # type: ignore[attr-defined]
        if res.get("busy"):
            return
        return

    logger.info(
        "SYSTEM",
        "app.start",
        f"BookTracker v{APP_VERSION} 本機伺服器啟動：{url}",
        f"爬蟲目錄：{get_app_root() / 'scrapers'}\n紀錄目錄：{get_logs_dir()}",
    )
    app.scheduler.start()  # type: ignore[attr-defined]
    app.barcode_scanner.start()  # type: ignore[attr-defined]
    threading.Timer(6.0, lambda: app.check_release_countdown(False)).start()  # type: ignore[attr-defined]
    # v4.1.0：開程式 18 秒後自動檢查今日是否尚未跑過每日滴灌，若尚未執行便依設定本數於背景自動補一批（一天最多 1 次）
    threading.Timer(18.0, lambda: app.run_daily_drip_backfill(False)).start()  # type: ignore[attr-defined]
    # v5.0.2（規則 #11）：開程式 20 秒後檢查是否完成本版擴表首次自動雲端同步（創作人主檔／_人物外部ID／簽名收藏）
    threading.Timer(20.0, lambda: app.run_startup_schema_cloud_sync(False)).start()  # type: ignore[attr-defined]
    # v5.0.2：開程式 22 秒後自動執行日文版→台版封面背景巡檢（涵蓋書架既有日文封面，滿 210 天自動停止）
    threading.Timer(22.0, lambda: app.run_jp_cover_upgrade_patrol(False, 25)).start()  # type: ignore[attr-defined]
    # v4.2.0：開程式 25 秒後自動檢查孤兒封面 48 小時刪除排程（安全防呆：空書單絕不刪除）
    threading.Timer(25.0, lambda: app.run_orphan_cover_reconcile(force=True)).start()  # type: ignore[attr-defined]

    def _graceful_quit() -> None:
        try:
            app.flush_doujin_circles_sync(wait=True)  # type: ignore[attr-defined]
        except Exception:
            pass
        try:
            app.sync_engine.flush_now(wait_if_busy=True, wait_timeout=10.0)  # type: ignore[attr-defined]
        except Exception:
            pass
        os._exit(0)

    if not args.no_tray:
        start_system_tray(
            base_url=url,
            on_fetch_now=lambda: app.scheduler.run_fetch_exclusive("manual"),  # type: ignore[attr-defined]
            on_quit=_graceful_quit,
            app_version=APP_VERSION,
        )

    if not args.no_browser and cfg.get("auto_open_browser", True):
        threading.Timer(0.9, lambda: webbrowser.open(url)).start()

    bp_cfg = cfg.get("beta_photo") or {}
    bind_host = "0.0.0.0" if (bp_cfg.get("enabled") and bp_cfg.get("lan_enabled")) else "127.0.0.1"
    try:
        from waitress import serve

        serve(app, host=bind_host, port=port, threads=20)
    except ImportError:
        app.run(host=bind_host, port=port, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
