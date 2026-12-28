"""
全動作流程 LOG 紀錄中心（core/logger.py，v4.13.3 升級版）：
- 標準 12 模組枚舉（相容舊分類別名自動正規化）與跨執行緒 trace_id 串聯
- 記憶體熱快取上限（預設 2,000 筆）確保低記憶體佔用
- 依檔案大小自動輪轉壓縮歸檔（預設單檔 50 MB → logs/archive/BookTracker_LOG_YYYYMMDD-HHMMSS_001.zip）
- 封存總量上限控管（預設 500 MB，支援 prune_oldest 自動淘汰或 warn_only 僅提醒）
- 支援串流檢索歷史 .zip 封存檔（絕不將整包壓縮檔載入記憶體）
- LOG 與封存檔嚴格留存本機，絕不上傳 Google 試算表
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
import json
from pathlib import Path
import re
import threading
import uuid
import zipfile
from typing import Any, Dict, Iterator, List, Optional, Tuple

from core.config import load_config
from core.paths import get_logs_dir

MIN_MAX_ENTRIES = 100
MAX_MAX_ENTRIES = 20000
DEFAULT_MAX_ENTRIES = 2000
DEFAULT_MEMORY_HOT_LIMIT = 2000

MIN_FILE_MB = 1
MAX_FILE_MB = 200
DEFAULT_MAX_FILE_MB = 50

MIN_ARCHIVE_TOTAL_MB = 50
MAX_ARCHIVE_TOTAL_MB = 5000
DEFAULT_MAX_ARCHIVE_TOTAL_MB = 500

VALID_OVERFLOW_POLICIES = ("prune_oldest", "warn_only")

# 標準 12 模組枚舉（code -> 繁體中文顯示標籤）
STANDARD_MODULES: Dict[str, str] = {
    "SYSTEM": "系統",
    "SYNC": "雲端同步",
    "FETCH": "新書抓取",
    "BOOKS": "書單管理",
    "SERIES": "系列整理",
    "DOUJIN": "同人社團",
    "COLLECTION": "收藏簽名",
    "MEDIA": "封面圖庫",
    "BARCODE": "條碼掃描",
    "EXTENSION": "瀏覽器套件",
    "MIGRATION": "資料遷移",
    "RULES": "規則引擎",
}

_ALIAS_TO_MODULE: Dict[str, str] = {
    # SYSTEM
    "system": "SYSTEM",
    "系統": "SYSTEM",
    "設定": "SYSTEM",
    "排程": "SYSTEM",
    "備份": "SYSTEM",
    "診斷": "SYSTEM",
    "健康檢查": "SYSTEM",
    # SYNC
    "sync": "SYNC",
    "雲端同步": "SYNC",
    "同步": "SYNC",
    "試算表": "SYNC",
    "表單": "SYNC",
    "雲端": "SYNC",
    "回滾": "SYNC",
    "gas": "SYNC",
    # FETCH
    "fetch": "FETCH",
    "新書抓取": "FETCH",
    "抓書": "FETCH",
    "爬蟲": "FETCH",
    "新書": "FETCH",
    "discord": "FETCH",
    "通知": "FETCH",
    # BOOKS
    "books": "BOOKS",
    "書單管理": "BOOKS",
    "書單": "BOOKS",
    "待購": "BOOKS",
    "已購": "BOOKS",
    "書架": "BOOKS",
    "匯入": "BOOKS",
    # SERIES
    "series": "SERIES",
    "系列整理": "SERIES",
    "系列": "SERIES",
    "追蹤": "SERIES",
    "整理": "SERIES",
    "一致化": "SERIES",
    # DOUJIN
    "doujin": "DOUJIN",
    "同人社團": "DOUJIN",
    "同人": "DOUJIN",
    "社團": "DOUJIN",
    "哈密瓜": "DOUJIN",
    "虎之穴": "DOUJIN",
    # COLLECTION
    "collection": "COLLECTION",
    "收藏簽名": "COLLECTION",
    "收藏": "COLLECTION",
    "簽名": "COLLECTION",
    "創作者": "COLLECTION",
    # MEDIA
    "media": "MEDIA",
    "封面圖庫": "MEDIA",
    "封面": "MEDIA",
    "圖庫": "MEDIA",
    # BARCODE
    "barcode": "BARCODE",
    "條碼掃描": "BARCODE",
    "條碼": "BARCODE",
    "條碼槍": "BARCODE",
    # EXTENSION
    "extension": "EXTENSION",
    "瀏覽器套件": "EXTENSION",
    "擴充套件": "EXTENSION",
    "瀏覽器": "EXTENSION",
    "插件": "EXTENSION",
    # MIGRATION
    "migration": "MIGRATION",
    "資料遷移": "MIGRATION",
    "遷移": "MIGRATION",
    "資料庫": "MIGRATION",
    # RULES
    "rules": "RULES",
    "規則引擎": "RULES",
    "規則": "RULES",
    "黑名單": "RULES",
    "關注": "RULES",
}

_TOKEN_PATTERNS = [
    re.compile(r"(Bot\s+)[A-Za-z0-9._\-]{20,}", re.IGNORECASE),
    re.compile(r"((?:token|api_key|key)\s*[=:]\s*[\"']?)([A-Za-z0-9._\-]{12,})", re.IGNORECASE),
]

_TRACE_LOCAL = threading.local()


def new_trace_id(prefix: str = "tr") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def get_trace_id() -> str:
    return str(getattr(_TRACE_LOCAL, "trace_id", "") or "")


def set_trace_id(trace_id: str) -> str:
    tid = str(trace_id or "").strip()
    _TRACE_LOCAL.trace_id = tid
    return tid


@contextmanager
def trace_context(trace_id: Optional[str] = None) -> Iterator[str]:
    prev = get_trace_id()
    cur = str(trace_id or "").strip() or new_trace_id()
    set_trace_id(cur)
    try:
        yield cur
    finally:
        set_trace_id(prev)


def normalize_module(category_or_module: Any) -> Tuple[str, str]:
    """將任意模組代碼或舊分類名稱正規化為 (STANDARD_CODE, 繁體中文標籤)。"""
    raw = str(category_or_module or "").strip()
    if not raw:
        return "SYSTEM", STANDARD_MODULES["SYSTEM"]
    up = raw.upper()
    if up in STANDARD_MODULES:
        return up, STANDARD_MODULES[up]
    lo = raw.lower()
    if lo in _ALIAS_TO_MODULE:
        code = _ALIAS_TO_MODULE[lo]
        return code, STANDARD_MODULES[code]
    if raw in _ALIAS_TO_MODULE:
        code = _ALIAS_TO_MODULE[raw]
        return code, STANDARD_MODULES[code]
    # 部分比對常見關鍵字
    for k, code in _ALIAS_TO_MODULE.items():
        if len(k) >= 2 and k in lo:
            return code, STANDARD_MODULES[code]
    return "SYSTEM", STANDARD_MODULES["SYSTEM"]


def _clamp_max_entries(val: Any) -> int:
    try:
        n = int(val)
    except Exception:
        n = DEFAULT_MAX_ENTRIES
    return max(MIN_MAX_ENTRIES, min(MAX_MAX_ENTRIES, n))


def _clamp_file_mb(val: Any) -> int:
    try:
        n = int(float(val))
    except Exception:
        n = DEFAULT_MAX_FILE_MB
    return max(MIN_FILE_MB, min(MAX_FILE_MB, n))


def _clamp_archive_total_mb(val: Any) -> int:
    try:
        n = int(float(val))
    except Exception:
        n = DEFAULT_MAX_ARCHIVE_TOTAL_MB
    return max(MIN_ARCHIVE_TOTAL_MB, min(MAX_ARCHIVE_TOTAL_MB, n))


def _normalize_overflow_policy(val: Any) -> str:
    s = str(val or "").strip().lower()
    return s if s in VALID_OVERFLOW_POLICIES else "prune_oldest"


def _sanitize_text(text: str) -> str:
    if not text:
        return ""
    s = str(text)
    s = _TOKEN_PATTERNS[0].sub(r"\1***REDACTED***", s)
    s = _TOKEN_PATTERNS[1].sub(r"\1***REDACTED***", s)
    return s


def _format_plain_line(entry: Dict[str, Any]) -> str:
    lvl = str(entry.get("level") or "INFO").upper().ljust(7)
    mod = str(entry.get("module") or "SYSTEM")
    cat = str(entry.get("category") or STANDARD_MODULES.get(mod, "系統"))
    act = str(entry.get("action") or "")
    tid = str(entry.get("trace_id") or "").strip()
    tid_seg = f" [trace:{tid}]" if tid else ""
    msg = str(entry.get("message") or "").replace("\r", " ").replace("\n", " ")
    det = str(entry.get("details") or "").strip()
    head = f"[{entry.get('ts', '')}] [{lvl}] [{mod}/{cat}]{tid_seg} ({act}) {msg}"
    if det:
        det_one = " | ".join(line.strip() for line in det.splitlines() if line.strip())
        if len(det_one) > 600:
            det_one = det_one[:600] + "..."
        return f"{head} :: {det_one}"
    return head


def _matches_category_filter(entry: Dict[str, Any], cat_filter: str) -> bool:
    if not cat_filter:
        return True
    cf = cat_filter.strip()
    if not cf:
        return True
    if cf == str(entry.get("category") or ""):
        return True
    if cf.upper() == str(entry.get("module") or "").upper():
        return True
    if cf == str(entry.get("raw_category") or ""):
        return True
    # 若傳入舊別名（例如「試算表」），先對應標準模組比對
    target_mod, target_lbl = normalize_module(cf)
    entry_mod = str(entry.get("module") or "")
    if not entry_mod:
        entry_mod, _ = normalize_module(entry.get("category") or "")
    return entry_mod == target_mod or str(entry.get("category") or "") == target_lbl


class ActionLogger:
    """線程安全的結構化動作紀錄中心，支援 12 模組分類、大小輪轉壓縮歸檔與串流檢索。"""

    def __init__(
        self,
        logs_dir: Optional[Path] = None,
        max_entries: Optional[int] = None,
        *,
        max_file_mb: Optional[int] = None,
        max_archive_total_mb: Optional[int] = None,
        archive_overflow_policy: Optional[str] = None,
        max_file_bytes: Optional[int] = None,
        max_archive_total_bytes: Optional[int] = None,
    ):
        self._lock = threading.RLock()
        self._logs_dir = Path(logs_dir) if logs_dir else get_logs_dir()
        self._logs_dir.mkdir(parents=True, exist_ok=True)
        self._archive_dir = self._logs_dir / "archive"
        self._jsonl_path = self._logs_dir / "activity.jsonl"
        self._plain_path = self._logs_dir / "activity.log"

        cfg_log: Dict[str, Any] = {}
        try:
            cfg = load_config()
            cfg_log = dict(cfg.get("logging") or {})
        except Exception:
            cfg_log = {}

        # 若測試或外部明確指定 max_entries，維持舊版筆數上限磁碟裁切相容性；否則採用大小輪轉 + 熱快取
        self._enforce_entry_cap_on_disk = max_entries is not None
        if max_entries is None:
            raw_me = cfg_log.get("memory_hot_limit", cfg_log.get("max_entries", DEFAULT_MEMORY_HOT_LIMIT))
        else:
            raw_me = max_entries
        self._max_entries = _clamp_max_entries(raw_me)

        self._max_file_mb = _clamp_file_mb(
            max_file_mb if max_file_mb is not None else cfg_log.get("max_file_mb", DEFAULT_MAX_FILE_MB)
        )
        self._max_archive_total_mb = _clamp_archive_total_mb(
            max_archive_total_mb
            if max_archive_total_mb is not None
            else cfg_log.get("max_archive_total_mb", DEFAULT_MAX_ARCHIVE_TOTAL_MB)
        )
        self._archive_overflow_policy = _normalize_overflow_policy(
            archive_overflow_policy
            if archive_overflow_policy is not None
            else cfg_log.get("archive_overflow_policy", "prune_oldest")
        )

        # 允許單元測試注入小位元組門檻進行快速封存測試
        self._max_file_bytes_override = int(max_file_bytes) if max_file_bytes is not None else None
        self._max_archive_total_bytes_override = (
            int(max_archive_total_bytes) if max_archive_total_bytes is not None else None
        )

        self._entries: List[Dict[str, Any]] = []
        self._next_id = 1
        self._disk_line_count = 0
        self._archive_overflow_warning = False
        self._last_rotated_at = ""
        self._load_existing()

    @property
    def logs_dir(self) -> Path:
        return self._logs_dir

    @property
    def archive_dir(self) -> Path:
        return self._archive_dir

    @property
    def jsonl_path(self) -> Path:
        return self._jsonl_path

    @property
    def plain_path(self) -> Path:
        return self._plain_path

    @property
    def max_entries(self) -> int:
        with self._lock:
            return self._max_entries

    def _effective_max_file_bytes(self) -> int:
        if self._max_file_bytes_override is not None:
            return max(512, self._max_file_bytes_override)
        return self._max_file_mb * 1024 * 1024

    def _effective_max_archive_bytes(self) -> int:
        if self._max_archive_total_bytes_override is not None:
            return max(512, self._max_archive_total_bytes_override)
        return self._max_archive_total_mb * 1024 * 1024

    def _load_existing(self) -> None:
        with self._lock:
            if not self._jsonl_path.exists():
                return
            loaded: List[Dict[str, Any]] = []
            total_lines = 0
            try:
                with self._jsonl_path.open("r", encoding="utf-8", errors="replace") as fh:
                    for line in fh:
                        s = line.strip()
                        if not s:
                            continue
                        total_lines += 1
                        try:
                            obj = json.loads(s)
                            if isinstance(obj, dict):
                                if "module" not in obj:
                                    mod, lbl = normalize_module(obj.get("category"))
                                    obj["module"] = mod
                                    obj.setdefault("raw_category", str(obj.get("category") or ""))
                                    obj["category"] = lbl
                                loaded.append(obj)
                                # 僅常駐最新 _max_entries 筆熱快取，避免大檔啟動撐爆記憶體
                                if len(loaded) > self._max_entries:
                                    loaded = loaded[-self._max_entries :]
                        except Exception:
                            continue
            except Exception:
                loaded = []

            self._entries = loaded
            self._disk_line_count = total_lines

            if self._enforce_entry_cap_on_disk and total_lines > self._max_entries:
                self._rewrite_files_locked()

            max_id = 0
            for item in self._entries:
                try:
                    max_id = max(max_id, int(item.get("id") or 0))
                except Exception:
                    pass
            self._next_id = max_id + 1

    def _rewrite_files_locked(self) -> None:
        """將目前記憶體中的 entries 原子寫回 activity.jsonl 與 activity.log。"""
        self._logs_dir.mkdir(parents=True, exist_ok=True)
        jsonl_text = "\n".join(json.dumps(e, ensure_ascii=False) for e in self._entries)
        if jsonl_text:
            jsonl_text += "\n"
        plain_text = "\n".join(_format_plain_line(e) for e in self._entries)
        if plain_text:
            plain_text += "\n"

        tmp_j = self._logs_dir / "activity.jsonl.tmp"
        tmp_p = self._logs_dir / "activity.log.tmp"
        tmp_j.write_text(jsonl_text, encoding="utf-8")
        tmp_j.replace(self._jsonl_path)
        tmp_p.write_text(plain_text, encoding="utf-8")
        tmp_p.replace(self._plain_path)
        self._disk_line_count = len(self._entries)

    def _active_files_size_locked(self) -> int:
        total = 0
        for p in (self._jsonl_path, self._plain_path):
            try:
                if p.exists():
                    total += p.stat().st_size
            except Exception:
                pass
        return total

    def _enforce_archive_cap_locked(self) -> List[str]:
        """檢查 logs/archive/ 總大小上限，依策略淘汰最舊壓縮檔或發出溢位警示。"""
        removed: List[str] = []
        if not self._archive_dir.exists():
            self._archive_overflow_warning = False
            return removed
        zips = sorted(
            [p for p in self._archive_dir.glob("BookTracker_LOG_*.zip") if p.is_file()],
            key=lambda p: (p.name, p.stat().st_mtime_ns),
        )
        cap_bytes = self._effective_max_archive_bytes()
        total_bytes = sum(p.stat().st_size for p in zips)
        if total_bytes <= cap_bytes:
            self._archive_overflow_warning = False
            return removed

        if self._archive_overflow_policy == "warn_only":
            self._archive_overflow_warning = True
            return removed

        # prune_oldest：保留最新至少 1 份，其餘由最舊開始淘汰直到低於上限
        while len(zips) > 1 and total_bytes > cap_bytes:
            oldest = zips.pop(0)
            try:
                sz = oldest.stat().st_size
                oldest.unlink(missing_ok=True)
                total_bytes -= sz
                removed.append(oldest.name)
            except Exception:
                break
        self._archive_overflow_warning = total_bytes > cap_bytes
        return removed

    def _rotate_files_locked(self, reason: str = "size_limit") -> Optional[Dict[str, Any]]:
        """將目前 activity.jsonl 與 activity.log 壓縮歸檔至 logs/archive/BookTracker_LOG_YYYYMMDD-HHMMSS_NNN.zip。"""
        has_j = self._jsonl_path.exists() and self._jsonl_path.stat().st_size > 0
        has_p = self._plain_path.exists() and self._plain_path.stat().st_size > 0
        if not has_j and not has_p:
            return None

        self._archive_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        seq = 1
        while True:
            zip_name = f"BookTracker_LOG_{stamp}_{seq:03d}.zip"
            zip_path = self._archive_dir / zip_name
            if not zip_path.exists():
                break
            seq += 1

        orig_bytes = self._active_files_size_locked()
        tmp_zip = self._archive_dir / f".{zip_name}.tmp"
        with zipfile.ZipFile(tmp_zip, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            if has_j:
                zf.write(self._jsonl_path, arcname="activity.jsonl")
            if has_p:
                zf.write(self._plain_path, arcname="activity.log")
        tmp_zip.replace(zip_path)

        # 清空目前使用中的活動檔並重置磁碟行數
        self._jsonl_path.write_text("", encoding="utf-8")
        self._plain_path.write_text("", encoding="utf-8")
        self._entries = []
        self._disk_line_count = 0
        self._last_rotated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        pruned = self._enforce_archive_cap_locked()
        zip_size = zip_path.stat().st_size if zip_path.exists() else 0
        return {
            "archive_name": zip_name,
            "archive_path": str(zip_path),
            "original_bytes": orig_bytes,
            "compressed_bytes": zip_size,
            "pruned_archives": pruned,
            "overflow_warning": self._archive_overflow_warning,
            "reason": reason,
        }

    def rotate_now(self, reason: str = "manual") -> Dict[str, Any]:
        """手動立即封存目前活動 LOG 檔為 .zip 壓縮檔。"""
        with self._lock:
            res = self._rotate_files_locked(reason=reason)
        if res:
            pruned_txt = f"，並自動淘汰 {len(res['pruned_archives'])} 份最舊封存" if res["pruned_archives"] else ""
            self.info(
                "SYSTEM",
                "system.logs.rotate",
                f"已封存歷史 LOG 至 {res['archive_name']}（{res['original_bytes'] / 1024:.1f} KB → {res['compressed_bytes'] / 1024:.1f} KB{pruned_txt}）",
            )
            if res.get("overflow_warning"):
                self.warn(
                    "SYSTEM",
                    "system.logs.archive_overflow",
                    f"LOG 封存總容量已超過上限（{self._max_archive_total_mb} MB），目前策略為僅提醒（warn_only），請手動清理或提高上限。",
                )
            return {"ok": True, "rotated": True, **res}
        return {"ok": True, "rotated": False, "message": "目前活動 LOG 檔為空，無需封存"}

    def get_config(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "max_entries": self._max_entries,
                "memory_hot_limit": self._max_entries,
                "max_file_mb": self._max_file_mb,
                "max_archive_total_mb": self._max_archive_total_mb,
                "archive_overflow_policy": self._archive_overflow_policy,
            }

    def update_config(
        self,
        *,
        max_entries: Any = None,
        memory_hot_limit: Any = None,
        max_file_mb: Any = None,
        max_archive_total_mb: Any = None,
        archive_overflow_policy: Any = None,
    ) -> Dict[str, Any]:
        with self._lock:
            if memory_hot_limit is not None:
                self._max_entries = _clamp_max_entries(memory_hot_limit)
            elif max_entries is not None:
                self._max_entries = _clamp_max_entries(max_entries)
                self._enforce_entry_cap_on_disk = True
            if len(self._entries) > self._max_entries:
                self._entries = self._entries[-self._max_entries :]
                if self._enforce_entry_cap_on_disk:
                    self._rewrite_files_locked()
            elif self._enforce_entry_cap_on_disk and self._disk_line_count > self._max_entries:
                self._rewrite_files_locked()

            if max_file_mb is not None:
                self._max_file_mb = _clamp_file_mb(max_file_mb)
            if max_archive_total_mb is not None:
                self._max_archive_total_mb = _clamp_archive_total_mb(max_archive_total_mb)
            if archive_overflow_policy is not None:
                self._archive_overflow_policy = _normalize_overflow_policy(archive_overflow_policy)
            self._enforce_archive_cap_locked()
            return self.get_config()

    def set_max_entries(self, new_max: Any) -> int:
        clamped = _clamp_max_entries(new_max)
        with self._lock:
            self._max_entries = clamped
            self._enforce_entry_cap_on_disk = True
            if len(self._entries) > clamped:
                self._entries = self._entries[-clamped:]
                self._rewrite_files_locked()
            elif self._disk_line_count > clamped:
                self._rewrite_files_locked()
            return clamped

    def log(
        self,
        level: str,
        category: str,
        action: str,
        message: str,
        details: str = "",
        *,
        trace_id: str = "",
        source: str = "app",
    ) -> Dict[str, Any]:
        lvl = str(level or "INFO").upper()
        if lvl not in ("INFO", "SUCCESS", "WARN", "ERROR"):
            lvl = "INFO"
        mod_code, mod_label = normalize_module(category)
        raw_cat = str(category or "").strip() or mod_label
        eff_tid = str(trace_id or "").strip() or get_trace_id()
        entry: Dict[str, Any] = {
            "id": 0,
            "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "level": lvl,
            "module": mod_code,
            "category": mod_label,
            "raw_category": raw_cat,
            "action": str(action or "event"),
            "trace_id": eff_tid,
            "source": str(source or "app"),
            "message": _sanitize_text(message),
            "details": _sanitize_text(details)[:4000] if details else "",
        }
        rotated_info: Optional[Dict[str, Any]] = None
        with self._lock:
            entry["id"] = self._next_id
            self._next_id += 1
            self._entries.append(entry)
            trimmed = False
            if len(self._entries) > self._max_entries:
                self._entries = self._entries[-self._max_entries :]
                trimmed = True

            try:
                self._logs_dir.mkdir(parents=True, exist_ok=True)
                if self._enforce_entry_cap_on_disk:
                    if trimmed and (self._disk_line_count >= self._max_entries + 25 or self._max_entries <= 200):
                        self._rewrite_files_locked()
                    elif not self._jsonl_path.exists() or not self._plain_path.exists():
                        self._rewrite_files_locked()
                    else:
                        with self._jsonl_path.open("a", encoding="utf-8") as fj:
                            fj.write(json.dumps(entry, ensure_ascii=False) + "\n")
                        with self._plain_path.open("a", encoding="utf-8") as fp:
                            fp.write(_format_plain_line(entry) + "\n")
                        self._disk_line_count += 1
                        if self._disk_line_count > self._max_entries + 25:
                            self._rewrite_files_locked()
                else:
                    with self._jsonl_path.open("a", encoding="utf-8") as fj:
                        fj.write(json.dumps(entry, ensure_ascii=False) + "\n")
                    with self._plain_path.open("a", encoding="utf-8") as fp:
                        fp.write(_format_plain_line(entry) + "\n")
                    self._disk_line_count += 1
                    # 依檔案大小門檻自動壓縮歸檔（預設 50 MB）
                    if self._active_files_size_locked() >= self._effective_max_file_bytes():
                        rotated_info = self._rotate_files_locked(reason="size_limit")
            except Exception:
                pass

        if rotated_info and rotated_info.get("overflow_warning"):
            # 僅寫一次溢位提醒避免遞迴
            self._append_single_without_rotate(
                "WARN",
                "SYSTEM",
                "system.logs.archive_overflow",
                f"LOG 封存總量已超過上限（{self._max_archive_total_mb} MB），目前策略為僅提醒（warn_only）。",
            )
        return dict(entry)

    def _append_single_without_rotate(self, level: str, category: str, action: str, message: str) -> None:
        mod_code, mod_label = normalize_module(category)
        entry = {
            "id": 0,
            "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "level": level,
            "module": mod_code,
            "category": mod_label,
            "raw_category": mod_label,
            "action": action,
            "trace_id": get_trace_id(),
            "source": "app",
            "message": _sanitize_text(message),
            "details": "",
        }
        with self._lock:
            entry["id"] = self._next_id
            self._next_id += 1
            self._entries.append(entry)
            if len(self._entries) > self._max_entries:
                self._entries = self._entries[-self._max_entries :]
            try:
                with self._jsonl_path.open("a", encoding="utf-8") as fj:
                    fj.write(json.dumps(entry, ensure_ascii=False) + "\n")
                with self._plain_path.open("a", encoding="utf-8") as fp:
                    fp.write(_format_plain_line(entry) + "\n")
                self._disk_line_count += 1
            except Exception:
                pass

    def info(self, category: str, action: str, message: str, details: str = "", **kw: Any) -> Dict[str, Any]:
        return self.log("INFO", category, action, message, details, **kw)

    def success(self, category: str, action: str, message: str, details: str = "", **kw: Any) -> Dict[str, Any]:
        return self.log("SUCCESS", category, action, message, details, **kw)

    def warn(self, category: str, action: str, message: str, details: str = "", **kw: Any) -> Dict[str, Any]:
        return self.log("WARN", category, action, message, details, **kw)

    def error(self, category: str, action: str, message: str, details: str = "", **kw: Any) -> Dict[str, Any]:
        return self.log("ERROR", category, action, message, details, **kw)

    def list_archives(self) -> Dict[str, Any]:
        """列出 logs/archive/ 中所有已壓縮歸檔的 LOG .zip 清單與空間統計。"""
        with self._lock:
            archives: List[Dict[str, Any]] = []
            total_bytes = 0
            if self._archive_dir.exists():
                files = sorted(
                    [p for p in self._archive_dir.glob("BookTracker_LOG_*.zip") if p.is_file()],
                    key=lambda p: (p.name, p.stat().st_mtime_ns),
                    reverse=True,
                )
                for p in files:
                    try:
                        st = p.stat()
                        total_bytes += st.st_size
                        archives.append(
                            {
                                "filename": p.name,
                                "size_bytes": st.st_size,
                                "size_kb": round(st.st_size / 1024.0, 2),
                                "created_at": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                            }
                        )
                    except Exception:
                        continue
            return {
                "archive_dir": str(self._archive_dir),
                "archives": archives,
                "archive_count": len(archives),
                "archive_total_bytes": total_bytes,
                "archive_total_mb": round(total_bytes / (1024.0 * 1024.0), 3),
                "max_archive_total_mb": self._max_archive_total_mb,
                "archive_overflow_policy": self._archive_overflow_policy,
                "overflow_warning": self._archive_overflow_warning,
            }

    def search_archive(
        self,
        filename: str,
        *,
        level: str = "",
        category: str = "",
        keyword: str = "",
        trace_id: str = "",
        limit: int = 300,
    ) -> Dict[str, Any]:
        """串流讀取指定 .zip 封存檔內的 activity.jsonl（逐行過濾，絕不整包載入記憶體）。"""
        safe_name = Path(str(filename or "")).name
        if not safe_name or not safe_name.startswith("BookTracker_LOG_") or not safe_name.endswith(".zip"):
            return {"ok": False, "error": "無效的封存檔名"}
        zip_path = self._archive_dir / safe_name
        if not zip_path.exists() or not zip_path.is_file():
            return {"ok": False, "error": f"找不到封存檔：{safe_name}"}

        lvl_f = (level or "").strip().upper()
        cat_f = (category or "").strip()
        kw_f = (keyword or "").strip().lower()
        tid_f = (trace_id or "").strip()
        lim = max(1, min(2000, int(limit or 300)))

        matched: List[Dict[str, Any]] = []
        scanned = 0
        try:
            with zipfile.ZipFile(zip_path, mode="r") as zf:
                member = "activity.jsonl" if "activity.jsonl" in zf.namelist() else ""
                if not member:
                    return {"ok": False, "error": "封存檔內缺少 activity.jsonl"}
                with zf.open(member, mode="r") as raw_stream:
                    for raw_line in raw_stream:
                        s = raw_line.decode("utf-8", errors="replace").strip()
                        if not s:
                            continue
                        scanned += 1
                        try:
                            e = json.loads(s)
                            if not isinstance(e, dict):
                                continue
                        except Exception:
                            continue
                        if lvl_f and str(e.get("level") or "").upper() != lvl_f:
                            continue
                        if cat_f and not _matches_category_filter(e, cat_f):
                            continue
                        if tid_f and str(e.get("trace_id") or "") != tid_f:
                            continue
                        if kw_f:
                            hay = (
                                f"{e.get('ts','')} {e.get('module','')} {e.get('category','')} "
                                f"{e.get('action','')} {e.get('trace_id','')} {e.get('message','')} {e.get('details','')}"
                            ).lower()
                            if kw_f not in hay:
                                continue
                        matched.append(e)
                        if len(matched) > lim:
                            matched = matched[-lim:]
            matched.reverse()
            return {
                "ok": True,
                "filename": safe_name,
                "scanned_count": scanned,
                "filtered_count": len(matched),
                "entries": matched,
            }
        except Exception as exc:
            return {"ok": False, "error": f"讀取封存檔失敗：{exc}"}

    def query(
        self,
        level: str = "",
        category: str = "",
        keyword: str = "",
        limit: int = 300,
        *,
        module: str = "",
        trace_id: str = "",
    ) -> Dict[str, Any]:
        lvl_f = (level or "").strip().upper()
        cat_f = (module or category or "").strip()
        kw_f = (keyword or "").strip().lower()
        tid_f = (trace_id or "").strip()
        lim = max(1, min(5000, int(limit or 300)))

        with self._lock:
            items = list(self._entries)
            total_all = len(items)
            categories = sorted({str(e.get("category") or "系統") for e in items})
            counts_by_level = {"INFO": 0, "SUCCESS": 0, "WARN": 0, "ERROR": 0}
            counts_by_module: Dict[str, int] = {}
            unacked_error_count = 0
            for e in items:
                lv = str(e.get("level") or "INFO").upper()
                if lv in counts_by_level:
                    counts_by_level[lv] += 1
                if lv == "ERROR" and not e.get("acked"):
                    unacked_error_count += 1
                mc = str(e.get("module") or normalize_module(e.get("category"))[0])
                counts_by_module[mc] = counts_by_module.get(mc, 0) + 1

            filtered: List[Dict[str, Any]] = []
            for e in reversed(items):
                if lvl_f and str(e.get("level") or "").upper() != lvl_f:
                    continue
                if cat_f and not _matches_category_filter(e, cat_f):
                    continue
                if tid_f and str(e.get("trace_id") or "") != tid_f:
                    continue
                if kw_f:
                    hay = (
                        f"{e.get('ts','')} {e.get('module','')} {e.get('category','')} "
                        f"{e.get('action','')} {e.get('trace_id','')} {e.get('message','')} {e.get('details','')}"
                    ).lower()
                    if kw_f not in hay:
                        continue
                filtered.append(e)
                if len(filtered) >= lim:
                    break

            size_bytes = self._active_files_size_locked()
            arch_info = self.list_archives()

            return {
                "entries": filtered,
                "filtered_count": len(filtered),
                "total_count": total_all,
                "max_entries": self._max_entries,
                "memory_hot_limit": self._max_entries,
                "max_file_mb": self._max_file_mb,
                "max_archive_total_mb": self._max_archive_total_mb,
                "archive_overflow_policy": self._archive_overflow_policy,
                "overflow_warning": self._archive_overflow_warning,
                "counts_by_level": counts_by_level,
                "counts_by_module": counts_by_module,
                "standard_modules": [{"code": k, "label": v} for k, v in STANDARD_MODULES.items()],
                "unacked_error_count": unacked_error_count,
                "categories": categories,
                "logs_dir": str(self._logs_dir),
                "plain_log_path": str(self._plain_path),
                "jsonl_log_path": str(self._jsonl_path),
                "total_size_bytes": size_bytes,
                "archive_count": arch_info["archive_count"],
                "archive_total_bytes": arch_info["archive_total_bytes"],
                "archive_total_mb": arch_info["archive_total_mb"],
            }

    def ack_errors(self, entry_id: Optional[int] = None) -> Dict[str, Any]:
        """將單筆或全部 ERROR 紀錄標記為已確認（acked=True），關閉右上紅點高亮通知並保留紀錄備查。"""
        with self._lock:
            changed = 0
            for e in self._entries:
                if str(e.get("level") or "").upper() != "ERROR":
                    continue
                if entry_id is not None and int(e.get("id") or 0) != int(entry_id):
                    continue
                if not e.get("acked"):
                    e["acked"] = True
                    changed += 1
            if changed > 0:
                self._rewrite_files_locked()
            unacked = sum(
                1
                for e in self._entries
                if str(e.get("level") or "").upper() == "ERROR" and not e.get("acked")
            )
            return {
                "acked_count": changed,
                "unacked_error_count": unacked,
            }

    def clear(self) -> Dict[str, Any]:
        with self._lock:
            self._entries = []
            self._rewrite_files_locked()
        self.info("SYSTEM", "system.logs.clear", "已清空目前活動動作紀錄檔（歷史封存壓縮檔仍保留於 logs/archive/）")
        return self.query()


_GLOBAL_LOGGER: Optional[ActionLogger] = None
_GLOBAL_LOCK = threading.Lock()


def get_action_logger() -> ActionLogger:
    global _GLOBAL_LOGGER
    with _GLOBAL_LOCK:
        if _GLOBAL_LOGGER is None:
            _GLOBAL_LOGGER = ActionLogger()
        return _GLOBAL_LOGGER
