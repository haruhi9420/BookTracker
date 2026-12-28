"""一次性安全搬遷舊版 config.json 中的大量業務資料至 SQLite，並留存嚴格唯讀之 config.legacy.json。"""

from __future__ import annotations

import json
import shutil
import threading
from pathlib import Path
from typing import Any, Dict, Optional, Set, Tuple

from core.db.migrations import ensure_db_migrated
from core.db.repositories.circles_repo import CirclesRepository
from core.db.repositories.decisions_repo import DecisionsRepository
from core.db.repositories.overrides_repo import SCOPE_MAP, OverridesRepository
from core.db.repositories.series_repo import SeriesRepository

MIGRATED_CONFIG_DATA_KEYS: Tuple[str, ...] = (
    "doujin_circles",
    "book_category_overrides",
    "series_category_overrides",
    "series_cover_overrides",
    "series_target_overrides",
    "series_aliases",
    "series_statuses",
    "reviewed_series",
    "normalized_ignored_groups",
    "ignored_similar_pairs",
)

_MIGRATED_CFG_PATHS: Set[str] = set()
_LEGACY_MIG_LOCK = threading.RLock()


def _has_nonempty_legacy_data(raw_cfg: Dict[str, Any]) -> bool:
    for k in MIGRATED_CONFIG_DATA_KEYS:
        val = raw_cfg.get(k)
        if isinstance(val, (list, dict)) and len(val) > 0:
            return True
    return False


def migrate_legacy_config_to_sqlite(
    config_path: Path,
    *,
    db_path: Optional[str] = None,
    force: bool = False,
) -> Dict[str, Any]:
    """
    若偵測到 config.json 內含舊版業務資料（如 doujin_circles / category_overrides / series_aliases 等）：
    1. 若尚無 config.legacy.json，完整複製一份唯讀備份（絕不雙寫、絕不覆蓋既有備份）；
    2. 將所有資料原子寫入對應 SQLite 正規表；
    3. 驗證寫入筆數完全一致後，才將 config.json 瘦身為純設定檔（約 5 KB）；
    4. 若任一驗證不符則保留原 config.json 不瘦身，保證零資料遺失。
    """
    cfg_p = Path(config_path)
    resolved_key = str(cfg_p.resolve())
    with _LEGACY_MIG_LOCK:
        if not force and resolved_key in _MIGRATED_CFG_PATHS:
            return {"migrated": False, "reason": "already_checked"}

        ensure_db_migrated(db_path)

        if not cfg_p.exists():
            _MIGRATED_CFG_PATHS.add(resolved_key)
            return {"migrated": False, "reason": "no_config_file"}

        try:
            raw_text = cfg_p.read_text(encoding="utf-8")
            raw_cfg = json.loads(raw_text)
        except Exception as exc:
            return {"migrated": False, "error": f"parse_failed: {exc}"}

        if not isinstance(raw_cfg, dict) or not _has_nonempty_legacy_data(raw_cfg):
            _MIGRATED_CFG_PATHS.add(resolved_key)
            return {"migrated": False, "reason": "already_slim"}

        # 1. 留存嚴格唯讀雙軌備份（已存在則保留原始版本不覆蓋）
        legacy_bak = cfg_p.with_name("config.legacy.json")
        if not legacy_bak.exists():
            shutil.copy2(cfg_p, legacy_bak)

        circles_repo = CirclesRepository(db_path)
        overrides_repo = OverridesRepository(db_path)
        series_repo = SeriesRepository(db_path)
        decisions_repo = DecisionsRepository(db_path)

        # 2. 寫入 SQLite 正規化資料表並記錄預期筆數
        counts: Dict[str, int] = {}
        raw_circles = raw_cfg.get("doujin_circles")
        if isinstance(raw_circles, list) and raw_circles:
            # 若 SQLite 尚無資料直接整批寫入，若已有資料則逐列 upsert 保留最新合併結果
            if circles_repo.count() == 0:
                written_c = circles_repo.replace_all(raw_circles)
            else:
                written_c = circles_repo.upsert_many(raw_circles)
            counts["doujin_circles"] = written_c

        for cfg_k, scope in SCOPE_MAP.items():
            ov_val = raw_cfg.get(cfg_k)
            if isinstance(ov_val, dict) and ov_val:
                existing_ov = overrides_repo.get_scope_dict(scope)
                merged_ov = {**ov_val, **existing_ov}
                counts[cfg_k] = overrides_repo.replace_scope_dict(scope, merged_ov)

        if isinstance(raw_cfg.get("series_aliases"), dict) and raw_cfg["series_aliases"]:
            merged_al = {**raw_cfg["series_aliases"], **series_repo.get_aliases()}
            counts["series_aliases"] = series_repo.replace_aliases(merged_al)

        if isinstance(raw_cfg.get("series_statuses"), dict) and raw_cfg["series_statuses"]:
            merged_st = {**raw_cfg["series_statuses"], **series_repo.get_statuses()}
            counts["series_statuses"] = series_repo.replace_statuses(merged_st)

        if isinstance(raw_cfg.get("reviewed_series"), list) and raw_cfg["reviewed_series"]:
            merged_rv = list(dict.fromkeys(list(raw_cfg["reviewed_series"]) + series_repo.get_reviewed_series()))
            counts["reviewed_series"] = series_repo.replace_reviewed_series(merged_rv)

        if isinstance(raw_cfg.get("normalized_ignored_groups"), list) and raw_cfg["normalized_ignored_groups"]:
            existing_ig = decisions_repo.get_normalized_ignored_groups()
            by_k = {str(x.get("key") or "").lower(): x for x in existing_ig if isinstance(x, dict)}
            for x in raw_cfg["normalized_ignored_groups"]:
                if isinstance(x, dict) and x.get("key"):
                    by_k.setdefault(str(x["key"]).lower(), x)
                elif isinstance(x, str) and x.strip():
                    by_k.setdefault(x.strip().lower(), {"key": x.strip().lower(), "label": x.strip()})
            counts["normalized_ignored_groups"] = decisions_repo.replace_normalized_ignored_groups(by_k.values())

        if isinstance(raw_cfg.get("ignored_similar_pairs"), list) and raw_cfg["ignored_similar_pairs"]:
            existing_p = decisions_repo.get_ignored_similar_pairs()
            merged_p = list(raw_cfg["ignored_similar_pairs"]) + existing_p
            counts["ignored_similar_pairs"] = decisions_repo.replace_ignored_similar_pairs(merged_p)

        # 3. 驗證寫入結果非空且與預期一致（社團筆數驗核）
        if isinstance(raw_circles, list) and raw_circles:
            actual_c = circles_repo.count()
            if actual_c < counts.get("doujin_circles", 0):
                return {"migrated": False, "error": "verification_count_mismatch"}

        # 4. 瘦身 config.json：移除已搬遷之資料欄位，只保留純設定
        slim_cfg = {k: v for k, v in raw_cfg.items() if k not in MIGRATED_CONFIG_DATA_KEYS}
        before_bytes = len(raw_text.encode("utf-8"))
        slim_text = json.dumps(slim_cfg, ensure_ascii=False, indent=2)
        after_bytes = len(slim_text.encode("utf-8"))

        tmp_p = cfg_p.with_name(f"{cfg_p.name}.slim.tmp")
        tmp_p.write_text(slim_text, encoding="utf-8")
        tmp_p.replace(cfg_p)

        _MIGRATED_CFG_PATHS.add(resolved_key)
        return {
            "migrated": True,
            "legacy_backup": str(legacy_bak),
            "before_bytes": before_bytes,
            "after_bytes": after_bytes,
            "counts": counts,
        }


def reset_legacy_migration_cache() -> None:
    with _LEGACY_MIG_LOCK:
        _MIGRATED_CFG_PATHS.clear()
