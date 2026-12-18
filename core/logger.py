"""全動作流程 LOG 紀錄系統：寫入後台 logs/ 資料夾、嚴格限制筆數上限、並提供網頁即時查詢。"""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.config import load_config
from core.paths import get_logs_dir

MIN_MAX_ENTRIES = 100
MAX_MAX_ENTRIES = 20000
DEFAULT_MAX_ENTRIES = 1000

_TOKEN_PATTERNS = [
    re.compile(r"(Bot\s+)[A-Za-z0-9._\-]{20,}", re.IGNORECASE),
    re.compile(r"((?:token|api_key|key)\s*[=:]\s*[\"']?)([A-Za-z0-9._\-]{12,})", re.IGNORECASE),
]


def _clamp_max_entries(val: Any) -> int:
    try:
        n = int(val)
    except Exception:
        n = DEFAULT_MAX_ENTRIES
    return max(MIN_MAX_ENTRIES, min(MAX_MAX_ENTRIES, n))


def _sanitize_text(text: str) -> str:
    if not text:
        return ""
    s = str(text)
    s = _TOKEN_PATTERNS[0].sub(r"\1***REDACTED***", s)
    s = _TOKEN_PATTERNS[1].sub(r"\1***REDACTED***", s)
    return s


def _format_plain_line(entry: Dict[str, Any]) -> str:
    lvl = str(entry.get("level") or "INFO").upper().ljust(7)
    cat = str(entry.get("category") or "系統")
    act = str(entry.get("action") or "")
    msg = str(entry.get("message") or "").replace("\r", " ").replace("\n", " ")
    det = str(entry.get("details") or "").strip()
    head = f"[{entry.get('ts', '')}] [{lvl}] [{cat}] ({act}) {msg}"
    if det:
        det_one = " | ".join(line.strip() for line in det.splitlines() if line.strip())
        if len(det_one) > 600:
            det_one = det_one[:600] + "..."
        return f"{head} :: {det_one}"
    return head


class ActionLogger:
    """線程安全的結構化動作紀錄器，同時維護 logs/activity.jsonl 與人類易讀的 logs/activity.log。"""

    def __init__(self, logs_dir: Optional[Path] = None, max_entries: Optional[int] = None):
        self._lock = threading.RLock()
        self._logs_dir = Path(logs_dir) if logs_dir else get_logs_dir()
        self._logs_dir.mkdir(parents=True, exist_ok=True)
        self._jsonl_path = self._logs_dir / "activity.jsonl"
        self._plain_path = self._logs_dir / "activity.log"
        if max_entries is None:
            try:
                cfg = load_config()
                max_entries = (cfg.get("logging") or {}).get("max_entries", DEFAULT_MAX_ENTRIES)
            except Exception:
                max_entries = DEFAULT_MAX_ENTRIES
        self._max_entries = _clamp_max_entries(max_entries)
        self._entries: List[Dict[str, Any]] = []
        self._next_id = 1
        self._disk_line_count = 0
        self._load_existing()

    @property
    def logs_dir(self) -> Path:
        return self._logs_dir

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

    def _load_existing(self) -> None:
        with self._lock:
            if not self._jsonl_path.exists():
                return
            loaded: List[Dict[str, Any]] = []
            try:
                lines = self._jsonl_path.read_text(encoding="utf-8", errors="replace").splitlines()
                for line in lines:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                        if isinstance(obj, dict):
                            loaded.append(obj)
                    except Exception:
                        continue
            except Exception:
                loaded = []

            if len(loaded) > self._max_entries:
                loaded = loaded[-self._max_entries :]
                self._entries = loaded
                self._rewrite_files_locked()
            else:
                self._entries = loaded
                self._disk_line_count = len(loaded)

            max_id = 0
            for item in self._entries:
                try:
                    max_id = max(max_id, int(item.get("id") or 0))
                except Exception:
                    pass
            self._next_id = max_id + 1

    def _rewrite_files_locked(self) -> None:
        """將目前記憶體中的 entries（已依上限裁切）原子寫回 activity.jsonl 與 activity.log。"""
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

    def set_max_entries(self, new_max: Any) -> int:
        clamped = _clamp_max_entries(new_max)
        with self._lock:
            self._max_entries = clamped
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
    ) -> Dict[str, Any]:
        lvl = str(level or "INFO").upper()
        if lvl not in ("INFO", "SUCCESS", "WARN", "ERROR"):
            lvl = "INFO"
        entry: Dict[str, Any] = {
            "id": 0,
            "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "level": lvl,
            "category": str(category or "系統"),
            "action": str(action or "event"),
            "message": _sanitize_text(message),
            "details": _sanitize_text(details)[:4000] if details else "",
        }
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
                # 若超過筆數上限 + 緩衝（或檔案尚不存在），整檔裁切寫回確保磁碟檔案絕不無限成長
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
            except Exception:
                pass
            return dict(entry)

    def info(self, category: str, action: str, message: str, details: str = "") -> Dict[str, Any]:
        return self.log("INFO", category, action, message, details)

    def success(self, category: str, action: str, message: str, details: str = "") -> Dict[str, Any]:
        return self.log("SUCCESS", category, action, message, details)

    def warn(self, category: str, action: str, message: str, details: str = "") -> Dict[str, Any]:
        return self.log("WARN", category, action, message, details)

    def error(self, category: str, action: str, message: str, details: str = "") -> Dict[str, Any]:
        return self.log("ERROR", category, action, message, details)

    def query(
        self,
        level: str = "",
        category: str = "",
        keyword: str = "",
        limit: int = 300,
    ) -> Dict[str, Any]:
        lvl_f = (level or "").strip().upper()
        cat_f = (category or "").strip()
        kw_f = (keyword or "").strip().lower()
        lim = max(1, min(5000, int(limit or 300)))

        with self._lock:
            items = list(self._entries)
            total_all = len(items)
            categories = sorted({str(e.get("category") or "系統") for e in items})
            counts_by_level = {"INFO": 0, "SUCCESS": 0, "WARN": 0, "ERROR": 0}
            unacked_error_count = 0
            for e in items:
                lv = str(e.get("level") or "INFO").upper()
                if lv in counts_by_level:
                    counts_by_level[lv] += 1
                if lv == "ERROR" and not e.get("acked"):
                    unacked_error_count += 1

            filtered: List[Dict[str, Any]] = []
            for e in reversed(items):
                if lvl_f and str(e.get("level") or "").upper() != lvl_f:
                    continue
                if cat_f and str(e.get("category") or "") != cat_f:
                    continue
                if kw_f:
                    hay = f"{e.get('ts','')} {e.get('category','')} {e.get('action','')} {e.get('message','')} {e.get('details','')}".lower()
                    if kw_f not in hay:
                        continue
                filtered.append(e)
                if len(filtered) >= lim:
                    break

            size_bytes = 0
            for p in (self._jsonl_path, self._plain_path):
                try:
                    if p.exists():
                        size_bytes += p.stat().st_size
                except Exception:
                    pass

            return {
                "entries": filtered,
                "filtered_count": len(filtered),
                "total_count": total_all,
                "max_entries": self._max_entries,
                "counts_by_level": counts_by_level,
                "unacked_error_count": unacked_error_count,
                "categories": categories,
                "logs_dir": str(self._logs_dir),
                "plain_log_path": str(self._plain_path),
                "jsonl_log_path": str(self._jsonl_path),
                "total_size_bytes": size_bytes,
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
                1 for e in self._entries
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
        self.info("系統", "logs.clear", "已清空動作紀錄檔（logs/activity.log & activity.jsonl）")
        return self.query()


_GLOBAL_LOGGER: Optional[ActionLogger] = None
_GLOBAL_LOCK = threading.Lock()


def get_action_logger() -> ActionLogger:
    global _GLOBAL_LOGGER
    with _GLOBAL_LOCK:
        if _GLOBAL_LOGGER is None:
            _GLOBAL_LOGGER = ActionLogger()
        return _GLOBAL_LOGGER
