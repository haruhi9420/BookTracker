"""
資料匯出、雙軌自動備份（雲端輕量核心包 ＋ 本地指定路徑完整含圖實體包）、選擇性備份與一鍵智慧恢復服務（core/export_service.py，v5.1.14）：
- 每次打包自動內嵌 `backup_manifest.json` 資料結構描述檔（含 Schema 版本、內容結構與分區對照表），完全向下相容舊版純 DB 備份
- ☁️ 雲端 GAS 每日自動快照：永遠為輕量核心包（精簡 `booktracker.db` ＋ 系統設定檔 ＋ `backup_manifest.json`，**不含圖片檔案**，根絕 GAS 上傳超時；是否含完整密鑰與是否 `.btenc` 加密各自獨立開關）
- 📂 本地完整備份路徑（`local_full_backup_dir`）：有設定時同步打包一份單檔完整包（含精簡 DB ＋ 系統設定檔 ＋ **全部 4 區圖片實體** `covers/`・`media/creators/`・`collection_public/`・`collection_private/` ＋ `backup_manifest.json`），供 Google Drive 電腦版／OneDrive／NAS 正規同步；獨立留存份數（預設 3 份）與獨立加密開關（預設不加密，一鍵本地恢復免密碼）
- 支援一鍵智慧恢復（覆寫前自動備份現有 DB 至 `data/backups/db/`、舊設定至 `data/backups/config/`）
- 支援認證加密（PBKDF2-HMAC-SHA256 + SHA256-CTR + Encrypt-then-MAC）與 Google Drive 自動分塊上傳
- 備份路徑統一委派給 `core/paths.py` 的 `get_backups_dir()`（單一真相源）
"""

from __future__ import annotations

from datetime import datetime
import hashlib
import hmac
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import zipfile
from typing import Any, Dict, List, Optional

from core.db.connection import backup_db_file, get_db_path
from core.db.memory_index import get_memory_index
from core.db.migrations import CURRENT_SCHEMA_VERSION, ensure_db_migrated, reset_migration_cache
from core.paths import get_backups_dir, get_config_path, get_data_dir

BACKUP_MANIFEST_NAME = "backup_manifest.json"
BACKUP_BUNDLE_SCHEMA = "booktracker_backup_bundle_v2"
PORTABLE_CONFIG_NAME = "config_portable.json"
FULL_CONFIG_NAME = "config.json"

EPHEMERAL_KV_KEYS = (
    "latest_fetch",
    "enrich_cache",
    "books_com_enrich_cache",
    "scraper_last_raw",
)

_TOP_SECRET_CONFIG_KEYS = (
    "gas_url",
    "gas_token",
    "discord_bot_token",
    "discord_channel_ids",
    "google_books_api_key",
    "google_cse_api_key",
    "google_cse_cx",
    "drive_backup_password",
)

_NESTED_SECRET_CONFIG_KEYS: Dict[str, tuple[str, ...]] = {
    "notifications": (
        "discord_webhook_url",
        "release_discord_webhook_url",
        "telegram_bot_token",
        "telegram_chat_id",
        "telegram_allowed_chat_ids",
        "telegram_webhook_secret",
    ),
    "beta_photo": ("gemini_api_key", "access_token"),
}

_ENC_MAGIC = b"BTENC1\x00\x00"  # 8 bytes
_SALT_LEN = 16
_NONCE_LEN = 16
_MAC_LEN = 32
_PBKDF2_ITERS = 200_000


def _derive_keys(password: str, salt: bytes) -> tuple[bytes, bytes]:
    raw = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERS, dklen=64)
    return raw[:32], raw[32:]


def _xor_ctr_stream(data: bytes, enc_key: bytes, nonce: bytes) -> bytes:
    out = bytearray(len(data))
    mv = memoryview(data)
    counter = 0
    pos = 0
    n = len(data)
    while pos < n:
        block_key = hashlib.sha256(enc_key + nonce + counter.to_bytes(8, "big")).digest()
        chunk = mv[pos : pos + 32]
        clen = len(chunk)
        for i in range(clen):
            out[pos + i] = chunk[i] ^ block_key[i]
        pos += clen
        counter += 1
    return bytes(out)


def encrypt_backup_bytes(plaintext: bytes, password: str) -> bytes:
    """使用 PBKDF2-HMAC-SHA256 + CTR 串流 + Encrypt-then-MAC (HMAC-SHA256) 加密備份位元組。"""
    pwd = str(password or "")
    if not pwd:
        raise ValueError("加密密碼不可為空")
    salt = os.urandom(_SALT_LEN)
    nonce = os.urandom(_NONCE_LEN)
    enc_key, mac_key = _derive_keys(pwd, salt)
    ciphertext = _xor_ctr_stream(plaintext, enc_key, nonce)
    header = _ENC_MAGIC + salt + nonce
    tag = hmac.new(mac_key, header + ciphertext, hashlib.sha256).digest()
    return header + ciphertext + tag


def decrypt_backup_bytes(blob: bytes, password: str) -> bytes:
    """驗證完整性 MAC 並解密 .btenc 備份位元組。密碼錯誤或檔案遭竄改即拋出 ValueError。"""
    pwd = str(password or "")
    if not pwd:
        raise ValueError("解密密碼不可為空")
    min_len = len(_ENC_MAGIC) + _SALT_LEN + _NONCE_LEN + _MAC_LEN
    if len(blob) < min_len or not blob.startswith(_ENC_MAGIC):
        raise ValueError("非有效的 BookTracker 加密備份檔格式")
    off_salt = len(_ENC_MAGIC)
    off_nonce = off_salt + _SALT_LEN
    off_ct = off_nonce + _NONCE_LEN
    salt = blob[off_salt:off_nonce]
    nonce = blob[off_nonce:off_ct]
    ciphertext = blob[off_ct:-_MAC_LEN]
    tag = blob[-_MAC_LEN:]
    enc_key, mac_key = _derive_keys(pwd, salt)
    expected = hmac.new(mac_key, blob[:-_MAC_LEN], hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        raise ValueError("解密失敗：密碼錯誤或備份檔已損毀")
    return _xor_ctr_stream(ciphertext, enc_key, nonce)


def _strip_secrets_from_config_dict(raw_cfg: Dict[str, Any]) -> Dict[str, Any]:
    """回傳剔除所有本機密鑰、連線網址、Token 與 Webhook 後的可攜系統設定字典（絕不含佔位符）。"""
    clean = json.loads(json.dumps(raw_cfg if isinstance(raw_cfg, dict) else {}))
    for k in _TOP_SECRET_CONFIG_KEYS:
        clean.pop(k, None)
    for parent, child_keys in _NESTED_SECRET_CONFIG_KEYS.items():
        sub = clean.get(parent)
        if isinstance(sub, dict):
            for ck in child_keys:
                sub.pop(ck, None)
    return clean


def _deep_merge_portable_config(existing: Dict[str, Any], portable: Dict[str, Any]) -> Dict[str, Any]:
    """將去密鑰純系統設定安全合併至現有設定（保留本機所有密鑰、Token、GAS 網址與 Webhook 不被覆蓋）。"""
    base = json.loads(json.dumps(existing if isinstance(existing, dict) else {}))
    safe_in = _strip_secrets_from_config_dict(portable)
    for k, v in safe_in.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            merged_sub = dict(base[k])
            for sk, sv in v.items():
                merged_sub[sk] = sv
            base[k] = merged_sub
        else:
            base[k] = v
    return base


def _read_custom_cover_keys(db_file: Path) -> set[str]:
    if not db_file.exists():
        return set()
    try:
        conn = sqlite3.connect(str(db_file), timeout=10.0)
        try:
            row = conn.execute("SELECT value_json FROM kv_cache WHERE key = 'custom_cover_keys'").fetchone()
            if row and row[0]:
                arr = json.loads(row[0])
                if isinstance(arr, list):
                    return {str(x).strip() for x in arr if str(x).strip()}
        finally:
            conn.close()
    except Exception:
        pass
    return set()


def _is_backup_filename(name: str) -> bool:
    return (
        (
            name.startswith("BookTracker_DB_")
            or name.startswith("BookTracker_Backup_")
            or name.startswith("BookTracker_Full_")
        )
        and (name.endswith(".db.zip") or name.endswith(".db.zip.btenc") or name.endswith(".zip") or name.endswith(".btenc"))
    )


def get_backup_storage_summary(
    *,
    db_path: Optional[Path] = None,
    data_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """即時盤點資料庫與各分區圖片實際檔案數與容量（MB），供備份設定頁直觀顯示。"""
    src_db = Path(db_path) if db_path is not None else get_db_path()
    eff_data_dir = Path(data_dir) if data_dir is not None else src_db.parent

    def _dir_stat(p: Path) -> Dict[str, Any]:
        if not p.exists() or not p.is_dir():
            return {"count": 0, "size_bytes": 0, "size_mb": 0.0}
        files = [f for f in p.iterdir() if f.is_file() and not f.name.startswith(".")]
        sz = sum(f.stat().st_size for f in files)
        return {"count": len(files), "size_bytes": sz, "size_mb": round(sz / (1024.0 * 1024.0), 2)}

    db_bytes = src_db.stat().st_size if src_db.exists() else 0
    covers = _dir_stat(eff_data_dir / "covers")
    creators = _dir_stat(eff_data_dir / "media" / "creators")
    pub = _dir_stat(eff_data_dir / "media" / "collection_public")
    priv = _dir_stat(eff_data_dir / "media" / "collection_private")

    custom_keys = _read_custom_cover_keys(src_db)
    cov_dir = eff_data_dir / "covers"
    custom_cnt = 0
    custom_bytes = 0
    if custom_keys and cov_dir.exists() and cov_dir.is_dir():
        for fp in cov_dir.iterdir():
            if fp.is_file() and (fp.stem in custom_keys or fp.name in custom_keys):
                custom_cnt += 1
                custom_bytes += fp.stat().st_size

    personal_cnt = creators["count"] + pub["count"] + custom_cnt
    personal_bytes = creators["size_bytes"] + pub["size_bytes"] + custom_bytes
    return {
        "db": {"size_bytes": db_bytes, "size_mb": round(db_bytes / (1024.0 * 1024.0), 2)},
        "covers": covers,
        "custom_covers": {"count": custom_cnt, "size_bytes": custom_bytes, "size_mb": round(custom_bytes / (1024.0 * 1024.0), 2)},
        "creators": creators,
        "collection_public": pub,
        "collection_private": priv,
        "personal_non_private": {"count": personal_cnt, "size_bytes": personal_bytes, "size_mb": round(personal_bytes / (1024.0 * 1024.0), 2)},
    }


def create_slim_sqlite_backup(
    *,
    db_path: Optional[Path] = None,
    backups_dir: Optional[Path] = None,
    data_dir: Optional[Path] = None,
    config_path: Optional[Path] = None,
    local_keep_count: int = 7,
    encrypt_password: str = "",
    date_tag: str = "",
    include_db: bool = True,
    include_personal_media: bool = False,
    include_private_media: bool = True,
    include_all_covers: bool = False,
    include_portable_config: bool = True,
    include_full_config: bool = False,
    filename_prefix: str = "BookTracker_DB_",
    prune_old: bool = True,
) -> Dict[str, Any]:
    """
    安全產出結構化備份包（每次打包強制內嵌 `backup_manifest.json` 資料結構描述檔）：
    - include_db: 精簡 SQLite 副本（排除暫存快取並 VACUUM）
    - include_personal_media: 納入 `data/media/creators/`、`collection_public/`、選配 `collection_private/` 與自訂書封
    - include_all_covers: 納入全部 `data/covers/` 已下載書籍封面圖（換電腦搬家免重抓）
    - include_portable_config: 納入去密鑰完整系統設定檔 `config_portable.json`
    - include_full_config: 納入完整系統設定檔 `config.json`（含連線與密鑰；是否加密由呼叫端獨立控制）
    """
    if not (include_db or include_personal_media or include_all_covers or include_portable_config or include_full_config):
        return {"ok": False, "error": "請至少勾選一項要備份的項目（資料庫、圖片檔案或系統設定檔）"}

    pwd_clean = str(encrypt_password or "").strip()
    src_db = Path(db_path) if db_path is not None else get_db_path()
    eff_data_dir = Path(data_dir) if data_dir is not None else src_db.parent
    eff_cfg_path = Path(config_path) if config_path is not None else get_config_path()
    if include_db and not src_db.exists():
        return {"ok": False, "error": f"找不到資料庫檔案：{src_db}"}

    bdir = Path(backups_dir) if backups_dir is not None else get_backups_dir(data_dir=eff_data_dir)
    bdir.mkdir(parents=True, exist_ok=True)
    day_str = str(date_tag or "").strip() or datetime.now().strftime("%Y-%m-%d")
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    counts: Dict[str, int] = {
        "creators_media": 0,
        "collection_public": 0,
        "collection_private": 0,
        "custom_covers": 0,
        "all_covers": 0,
    }
    slim_db_bytes = 0
    src_db_bytes = src_db.stat().st_size if src_db.exists() else 0
    wrote_portable_cfg = False
    wrote_full_cfg = False

    with tempfile.TemporaryDirectory(prefix="bt_db_bak_") as td:
        tmp_db = Path(td) / "booktracker_slim.db"
        if include_db:
            src_conn = sqlite3.connect(str(src_db), timeout=15.0)
            dst_conn = sqlite3.connect(str(tmp_db))
            try:
                src_conn.backup(dst_conn)
            finally:
                src_conn.close()
                dst_conn.close()

            slim_conn = sqlite3.connect(str(tmp_db))
            try:
                tables = {
                    row[0]
                    for row in slim_conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                }
                placeholders = ",".join("?" for _ in EPHEMERAL_KV_KEYS)
                for kv_tbl in ("kv", "kv_cache"):
                    if kv_tbl in tables:
                        slim_conn.execute(f"DELETE FROM {kv_tbl} WHERE key IN ({placeholders})", EPHEMERAL_KV_KEYS)
                slim_conn.commit()
                slim_conn.execute("VACUUM")
                slim_conn.commit()
            finally:
                slim_conn.close()
            slim_db_bytes = tmp_db.stat().st_size

        tmp_zip = Path(td) / f"{filename_prefix}{day_str}.db.zip"
        with zipfile.ZipFile(tmp_zip, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            if include_db:
                zf.write(tmp_db, arcname="booktracker.db")

            if (include_full_config or include_portable_config) and eff_cfg_path.exists() and eff_cfg_path.is_file():
                try:
                    raw_cfg = json.loads(eff_cfg_path.read_text(encoding="utf-8"))
                except Exception:
                    raw_cfg = None
                if isinstance(raw_cfg, dict):
                    if include_full_config:
                        zf.writestr(FULL_CONFIG_NAME, json.dumps(raw_cfg, ensure_ascii=False, indent=2))
                        wrote_full_cfg = True
                    elif include_portable_config:
                        portable_cfg = _strip_secrets_from_config_dict(raw_cfg)
                        zf.writestr(PORTABLE_CONFIG_NAME, json.dumps(portable_cfg, ensure_ascii=False, indent=2))
                        wrote_portable_cfg = True

            if include_personal_media:
                media_zones = [
                    ("creators", "media/creators", "creators_media"),
                    ("collection_public", "media/collection_public", "collection_public"),
                ]
                if include_private_media:
                    media_zones.append(("collection_private", "media/collection_private", "collection_private"))
                for zname, arc_dir, cnt_k in media_zones:
                    zpath = eff_data_dir / "media" / zname
                    if zpath.exists() and zpath.is_dir():
                        for fp in sorted(zpath.iterdir()):
                            if fp.is_file():
                                zf.write(fp, arcname=f"{arc_dir}/{fp.name}")
                                counts[cnt_k] += 1

                # 若未選「全部已下載書籍封面圖」，仍自動備份使用者手動上傳替換的 custom_cover_keys
                if not include_all_covers:
                    custom_keys = _read_custom_cover_keys(src_db)
                    cov_dir = eff_data_dir / "covers"
                    if custom_keys and cov_dir.exists() and cov_dir.is_dir():
                        for fp in sorted(cov_dir.iterdir()):
                            if fp.is_file() and (fp.stem in custom_keys or fp.name in custom_keys):
                                zf.write(fp, arcname=f"covers_custom/{fp.name}")
                                counts["custom_covers"] += 1

            if include_all_covers:
                cov_dir = eff_data_dir / "covers"
                if cov_dir.exists() and cov_dir.is_dir():
                    for fp in sorted(cov_dir.iterdir()):
                        if fp.is_file():
                            zf.write(fp, arcname=f"covers/{fp.name}")
                            counts["all_covers"] += 1

            manifest = {
                "schema": BACKUP_BUNDLE_SCHEMA,
                "db_schema_version": CURRENT_SCHEMA_VERSION,
                "created_at": now_str,
                "contents": {
                    "database": bool(include_db),
                    "portable_config": bool(wrote_portable_cfg),
                    "full_config": bool(wrote_full_cfg),
                    "personal_media": bool(include_personal_media),
                    "private_media": bool(include_personal_media and include_private_media),
                    "custom_covers": bool(include_personal_media and not include_all_covers and counts["custom_covers"] > 0),
                    "all_covers": bool(include_all_covers),
                },
                "layout": {
                    "database": "booktracker.db",
                    "portable_config": PORTABLE_CONFIG_NAME,
                    "full_config": FULL_CONFIG_NAME,
                    "creators_media": "media/creators/",
                    "collection_public": "media/collection_public/",
                    "collection_private": "media/collection_private/",
                    "custom_covers": "covers_custom/",
                    "all_covers": "covers/",
                },
                "counts": counts,
                "total_media_files": sum(counts.values()),
            }
            zf.writestr(BACKUP_MANIFEST_NAME, json.dumps(manifest, ensure_ascii=False, indent=2))

        raw_zip_bytes = tmp_zip.read_bytes()

    encrypted = bool(pwd_clean)
    ext_suffix = ".db.zip.btenc" if encrypted else ".db.zip"
    if filename_prefix != "BookTracker_DB_":
        ext_suffix = ".btenc" if encrypted else ".zip"
    final_bytes = encrypt_backup_bytes(raw_zip_bytes, pwd_clean) if encrypted else raw_zip_bytes
    filename = f"{filename_prefix}{day_str}{ext_suffix}"

    dest_path = bdir / filename
    tmp_out = bdir / f".{filename}.tmp"
    tmp_out.write_bytes(final_bytes)
    tmp_out.replace(dest_path)

    pruned = (
        prune_local_backups(bdir, keep_count=max(1, int(local_keep_count or 7)), prefix=filename_prefix)
        if prune_old
        else []
    )
    return {
        "ok": True,
        "filename": filename,
        "file_path": str(dest_path),
        "source_db_bytes": src_db_bytes,
        "slim_db_bytes": slim_db_bytes,
        "size_bytes": len(final_bytes),
        "encrypted": encrypted,
        "created_at": now_str,
        "manifest": manifest,
        "pruned_local": pruned,
    }


def prune_local_backups(backups_dir: Path, keep_count: int = 7, *, prefix: str = "BookTracker_DB_") -> List[str]:
    if not backups_dir.exists():
        return []
    files = sorted(
        [
            p
            for p in backups_dir.iterdir()
            if p.is_file()
            and p.name.startswith(prefix)
            and (p.name.endswith(".db.zip") or p.name.endswith(".db.zip.btenc") or p.name.endswith(".zip") or p.name.endswith(".btenc"))
        ],
        key=lambda p: (p.name, p.stat().st_mtime_ns),
    )
    removed: List[str] = []
    while len(files) > max(1, int(keep_count)):
        oldest = files.pop(0)
        try:
            oldest.unlink(missing_ok=True)
            removed.append(oldest.name)
        except Exception:
            break
    return removed


def list_local_backups(backups_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    bdir = Path(backups_dir) if backups_dir is not None else get_backups_dir()
    if not bdir.exists() or not bdir.is_dir():
        return []
    out: List[Dict[str, Any]] = []
    files = sorted(
        [p for p in bdir.iterdir() if p.is_file() and _is_backup_filename(p.name)],
        key=lambda p: (p.stat().st_mtime_ns, p.name),
        reverse=True,
    )
    for p in files:
        st = p.stat()
        out.append(
            {
                "filename": p.name,
                "size_bytes": st.st_size,
                "size_mb": round(st.st_size / (1024.0 * 1024.0), 3),
                "encrypted": p.name.endswith(".btenc"),
                "created_at": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
            }
        )
    return out


def _open_backup_zip_bytes(raw: bytes, filename: str = "", password: str = "") -> tuple[bytes, bool]:
    is_enc = filename.endswith(".btenc") or raw.startswith(_ENC_MAGIC)
    if is_enc:
        return decrypt_backup_bytes(raw, password), True
    return raw, False


def inspect_backup_bytes(raw: bytes, *, filename: str = "", password: str = "") -> Dict[str, Any]:
    """預檢備份檔結構（支援 .zip 與加密 .btenc；自動辨識 v2 manifest 與舊版 v1 純 DB 包）。"""
    zip_bytes, is_enc = _open_backup_zip_bytes(raw, filename=filename, password=password)
    with tempfile.TemporaryDirectory(prefix="bt_bak_inspect_") as td:
        zpath = Path(td) / "inspect.zip"
        zpath.write_bytes(zip_bytes)
        try:
            with zipfile.ZipFile(zpath, "r") as zf:
                names = zf.namelist()
                manifest: Dict[str, Any] = {}
                if BACKUP_MANIFEST_NAME in names:
                    try:
                        manifest = json.loads(zf.read(BACKUP_MANIFEST_NAME).decode("utf-8"))
                    except Exception:
                        manifest = {}
                has_db = "booktracker.db" in names
                has_portable_cfg = PORTABLE_CONFIG_NAME in names
                has_full_cfg = FULL_CONFIG_NAME in names
                counts = {
                    "creators_media": sum(1 for n in names if n.startswith("media/creators/") and not n.endswith("/")),
                    "collection_public": sum(1 for n in names if n.startswith("media/collection_public/") and not n.endswith("/")),
                    "collection_private": sum(1 for n in names if n.startswith("media/collection_private/") and not n.endswith("/")),
                    "custom_covers": sum(1 for n in names if n.startswith("covers_custom/") and not n.endswith("/")),
                    "all_covers": sum(1 for n in names if n.startswith("covers/") and not n.endswith("/")),
                }
                if not has_db and not has_portable_cfg and not has_full_cfg and sum(counts.values()) == 0:
                    return {"ok": False, "error": "此壓縮檔內未偵測到 BookTracker 資料庫、設定檔或圖片素材"}
                return {
                    "ok": True,
                    "filename": filename,
                    "encrypted": is_enc,
                    "schema": manifest.get("schema") or "booktracker_backup_bundle_v1_legacy",
                    "db_schema_version": manifest.get("db_schema_version") or 0,
                    "created_at": manifest.get("created_at") or "",
                    "has_database": has_db,
                    "has_portable_config": has_portable_cfg,
                    "has_full_config": has_full_cfg,
                    "counts": counts,
                    "total_media_files": sum(counts.values()),
                    "manifest": manifest,
                }
        except zipfile.BadZipFile:
            return {"ok": False, "error": "檔案非有效的 ZIP 備份格式（或尚未解密）"}


def restore_backup_bytes(
    raw: bytes,
    target_db_path: Path,
    *,
    filename: str = "",
    password: str = "",
    data_dir: Optional[Path] = None,
    config_path: Optional[Path] = None,
    restore_db: bool = True,
    restore_media: bool = True,
    restore_config: bool = True,
) -> Dict[str, Any]:
    """
    一鍵智慧恢復（依 `backup_manifest.json` 資料結構自動歸位資料庫、系統設定檔與所有分區圖片）：
    - 覆寫資料庫前自動先備份現有 DB 至 `data/backups/db/booktracker.db.pre_restore_*.bak`
    - 覆寫設定檔前自動先備份現有 `config.json` 至 `data/backups/config/config.pre_restore_*.json`
    - 若備份內為去密鑰純系統設定 `config_portable.json`，自動安全合併並完整保留本機原有密鑰／Token／Webhook
    - 強制校驗 SQLite `PRAGMA integrity_check == ok` 並升級至最新 Schema 版本
    - 圖片按結構歸位至 `data/media/{creators, collection_public, collection_private}/` 與 `data/covers/`
    """
    zip_bytes, _is_enc = _open_backup_zip_bytes(raw, filename=filename, password=password)
    eff_data_dir = Path(data_dir) if data_dir is not None else target_db_path.parent
    eff_cfg_path = Path(config_path) if config_path is not None else get_config_path()
    restored_counts: Dict[str, int] = {
        "creators_media": 0,
        "collection_public": 0,
        "collection_private": 0,
        "custom_covers": 0,
        "all_covers": 0,
    }
    restored_db = False
    restored_config_mode = ""
    pre_restore_bak = ""
    pre_restore_cfg_bak = ""
    manifest: Dict[str, Any] = {}
    ts_tag = datetime.now().strftime("%Y%m%d_%H%M%S")

    with tempfile.TemporaryDirectory(prefix="bt_db_restore_") as td:
        zpath = Path(td) / "restore.zip"
        zpath.write_bytes(zip_bytes)
        try:
            zf = zipfile.ZipFile(zpath, "r")
        except zipfile.BadZipFile:
            return {"ok": False, "error": "檔案非有效的 ZIP 備份格式"}

        with zf:
            names = zf.namelist()
            if BACKUP_MANIFEST_NAME in names:
                try:
                    manifest = json.loads(zf.read(BACKUP_MANIFEST_NAME).decode("utf-8"))
                except Exception:
                    manifest = {}

            has_db = "booktracker.db" in names
            has_full_cfg = FULL_CONFIG_NAME in names
            has_portable_cfg = PORTABLE_CONFIG_NAME in names
            has_any_media = any(
                (n.startswith("media/") or n.startswith("covers/") or n.startswith("covers_custom/")) and not n.endswith("/")
                for n in names
            )
            if not has_db and not has_full_cfg and not has_portable_cfg and not has_any_media:
                return {"ok": False, "error": "備份壓縮檔內缺少 booktracker.db、設定檔與任何圖片素材"}

            if restore_db and has_db:
                extracted = Path(td) / "booktracker.db"
                extracted.write_bytes(zf.read("booktracker.db"))
                chk = sqlite3.connect(str(extracted))
                try:
                    res = chk.execute("PRAGMA integrity_check").fetchone()
                    if not res or str(res[0]).lower() != "ok":
                        return {"ok": False, "error": "備份資料庫完整性檢查失敗"}
                finally:
                    chk.close()

                target_db_path.parent.mkdir(parents=True, exist_ok=True)
                if target_db_path.exists() and target_db_path.stat().st_size > 0:
                    bak = backup_db_file(target_db_path, f"pre_restore_{ts_tag}")
                    pre_restore_bak = str(bak) if bak else ""
                for side in (target_db_path.with_name(target_db_path.name + "-wal"), target_db_path.with_name(target_db_path.name + "-shm")):
                    try:
                        side.unlink(missing_ok=True)
                    except OSError:
                        pass
                tmp_dst = target_db_path.with_suffix(".db.restoring")
                tmp_dst.write_bytes(extracted.read_bytes())
                tmp_dst.replace(target_db_path)
                reset_migration_cache()
                ensure_db_migrated(str(target_db_path), force=True)
                try:
                    get_memory_index().invalidate_all()
                except Exception:
                    pass
                restored_db = True

            if restore_config and (has_full_cfg or has_portable_cfg):
                cfg_bak_dir = get_backups_dir("config", data_dir=eff_data_dir)
                existing_cfg: Dict[str, Any] = {}
                if eff_cfg_path.exists() and eff_cfg_path.is_file() and eff_cfg_path.stat().st_size > 0:
                    raw_old = eff_cfg_path.read_bytes()
                    bak_cfg_file = cfg_bak_dir / f"config.pre_restore_{ts_tag}.json"
                    bak_cfg_file.write_bytes(raw_old)
                    pre_restore_cfg_bak = str(bak_cfg_file)
                    try:
                        parsed_old = json.loads(raw_old.decode("utf-8"))
                        if isinstance(parsed_old, dict):
                            existing_cfg = parsed_old
                    except Exception:
                        existing_cfg = {}

                if has_full_cfg:
                    try:
                        incoming_full = json.loads(zf.read(FULL_CONFIG_NAME).decode("utf-8"))
                    except Exception:
                        return {"ok": False, "error": "備份內 config.json 格式損毀"}
                    if not isinstance(incoming_full, dict):
                        return {"ok": False, "error": "備份內 config.json 結構無效"}
                    eff_cfg_path.parent.mkdir(parents=True, exist_ok=True)
                    tmp_c = eff_cfg_path.with_name(f".{eff_cfg_path.name}.restoring")
                    tmp_c.write_text(json.dumps(incoming_full, ensure_ascii=False, indent=2), encoding="utf-8")
                    tmp_c.replace(eff_cfg_path)
                    restored_config_mode = "full"
                elif has_portable_cfg:
                    try:
                        incoming_port = json.loads(zf.read(PORTABLE_CONFIG_NAME).decode("utf-8"))
                    except Exception:
                        return {"ok": False, "error": "備份內 config_portable.json 格式損毀"}
                    if not isinstance(incoming_port, dict):
                        return {"ok": False, "error": "備份內 config_portable.json 結構無效"}
                    merged_cfg = _deep_merge_portable_config(existing_cfg, incoming_port)
                    eff_cfg_path.parent.mkdir(parents=True, exist_ok=True)
                    tmp_c = eff_cfg_path.with_name(f".{eff_cfg_path.name}.restoring")
                    tmp_c.write_text(json.dumps(merged_cfg, ensure_ascii=False, indent=2), encoding="utf-8")
                    tmp_c.replace(eff_cfg_path)
                    restored_config_mode = "portable"

            if restore_media and has_any_media:
                prefix_map = (
                    ("media/creators/", eff_data_dir / "media" / "creators", "creators_media"),
                    ("media/collection_public/", eff_data_dir / "media" / "collection_public", "collection_public"),
                    ("media/collection_private/", eff_data_dir / "media" / "collection_private", "collection_private"),
                    ("covers_custom/", eff_data_dir / "covers", "custom_covers"),
                    ("covers/", eff_data_dir / "covers", "all_covers"),
                )
                for n in names:
                    if n.endswith("/"):
                        continue
                    for pfx, dest_dir, cnt_k in prefix_map:
                        if n.startswith(pfx):
                            safe_name = Path(n).name
                            if not safe_name or safe_name in (".", ".."):
                                break
                            dest_dir.mkdir(parents=True, exist_ok=True)
                            (dest_dir / safe_name).write_bytes(zf.read(n))
                            restored_counts[cnt_k] += 1
                            break

    return {
        "ok": True,
        "restored_db": restored_db,
        "restored_path": str(target_db_path) if restored_db else "",
        "size_bytes": target_db_path.stat().st_size if (restored_db and target_db_path.exists()) else 0,
        "pre_restore_backup": pre_restore_bak,
        "restored_config_mode": restored_config_mode,
        "pre_restore_config_backup": pre_restore_cfg_bak,
        "restored_counts": restored_counts,
        "restored_media_total": sum(restored_counts.values()),
        "manifest": manifest,
    }


def restore_backup_to_path(
    backup_file: Path,
    target_db_path: Path,
    *,
    password: str = "",
    data_dir: Optional[Path] = None,
    config_path: Optional[Path] = None,
    restore_db: bool = True,
    restore_media: bool = True,
    restore_config: bool = True,
) -> Dict[str, Any]:
    """從本機 .zip / .db.zip / .btenc 備份檔一鍵還原資料庫、系統設定檔與分區圖片（完整向下相容舊版）。"""
    src = Path(backup_file)
    if not src.exists():
        return {"ok": False, "error": f"找不到備份檔：{src}"}
    return restore_backup_bytes(
        src.read_bytes(),
        target_db_path,
        filename=src.name,
        password=password,
        data_dir=data_dir,
        config_path=config_path,
        restore_db=restore_db,
        restore_media=restore_media,
        restore_config=restore_config,
    )


def run_daily_backup_pipeline(
    *,
    gas_client: Any = None,
    cfg: Optional[Dict[str, Any]] = None,
    db_path: Optional[Path] = None,
    backups_dir: Optional[Path] = None,
    config_path: Optional[Path] = None,
    upload_to_drive: bool = True,
) -> Dict[str, Any]:
    """
    v5.1.14 雙軌自動備份管線：
    - 軌 1（☁️ 雲端輕量核心包）：精簡 DB ＋ 系統設定檔 ＋ backup_manifest.json（**0 圖片，絕不因圖大超時**）→ 本機 `data/backups/` ＋ Google Drive
    - 軌 2（📂 本地完整備份路徑，若設定 `local_full_backup_dir`）：精簡 DB ＋ 系統設定檔 ＋ **全部 4 區圖片實體** ＋ backup_manifest.json → 寫入使用者指定資料夾供雲端桌面同步軟體正規上傳
    兩邊之「是否含完整密鑰」與「是否 `.btenc` 加密」皆各自獨立控制。
    """
    c = cfg or {}
    db_cfg = c.get("drive_backup") or {}
    local_keep = int(db_cfg.get("local_keep_count") or 7)
    drive_keep = int(db_cfg.get("drive_keep_count") or 30)
    folder_name = str(db_cfg.get("folder_name") or "BookTracker_Backups").strip() or "BookTracker_Backups"
    raw_pwd = str(c.get("drive_backup_password") or "").strip()

    cloud_encrypt_pwd = raw_pwd if bool(db_cfg.get("encrypt_enabled", False)) else ""
    cloud_full_cfg = bool(db_cfg.get("include_full_config", False))

    # 軌 1：輕量核心包（不含任何圖片檔案）
    local_res = create_slim_sqlite_backup(
        db_path=db_path,
        backups_dir=backups_dir,
        config_path=config_path,
        local_keep_count=local_keep,
        encrypt_password=cloud_encrypt_pwd,
        include_db=True,
        include_personal_media=False,
        include_private_media=False,
        include_all_covers=False,
        include_portable_config=not cloud_full_cfg,
        include_full_config=cloud_full_cfg,
        filename_prefix="BookTracker_DB_",
        prune_old=True,
    )
    if not local_res.get("ok"):
        return local_res

    drive_res: Dict[str, Any] = {"uploaded": False, "skipped": True}
    if upload_to_drive and gas_client is not None and getattr(gas_client, "is_configured", lambda: False)():
        try:
            up = gas_client.drive_backup_upload_file(
                Path(local_res["file_path"]),
                folder_name=folder_name,
                keep_count=drive_keep,
            )
            drive_res = {"uploaded": bool(up.get("ok")), **up}
        except Exception as exc:
            drive_res = {"uploaded": False, "ok": False, "error": str(exc)}

    # 軌 2：本地指定路徑完整實體備份包（含全部 4 區圖片實體：covers + creators + collection_public + collection_private）
    local_full_dir_str = str(db_cfg.get("local_full_backup_dir") or "").strip()
    local_full_res: Dict[str, Any] = {"enabled": False, "ok": False, "skipped": True}
    if local_full_dir_str:
        full_keep = max(1, min(30, int(db_cfg.get("local_full_keep_count") or 3)))
        full_inc_cfg = bool(db_cfg.get("local_full_include_full_config", True))
        full_encrypt_pwd = raw_pwd if bool(db_cfg.get("local_full_encrypt", False)) else ""
        try:
            fres = create_slim_sqlite_backup(
                db_path=db_path,
                backups_dir=Path(local_full_dir_str),
                config_path=config_path,
                local_keep_count=full_keep,
                encrypt_password=full_encrypt_pwd,
                include_db=True,
                include_personal_media=True,
                include_private_media=True,
                include_all_covers=True,
                include_portable_config=not full_inc_cfg,
                include_full_config=full_inc_cfg,
                filename_prefix="BookTracker_Full_",
                prune_old=True,
            )
            local_full_res = {"enabled": True, "skipped": False, **fres}
        except Exception as exc:
            local_full_res = {"enabled": True, "ok": False, "skipped": False, "error": str(exc)}

    return {
        "ok": True,
        "local": local_res,
        "drive": drive_res,
        "local_full": local_full_res,
        "filename": local_res["filename"],
        "size_bytes": local_res["size_bytes"],
        "encrypted": local_res["encrypted"],
        "created_at": local_res["created_at"],
        "manifest": local_res.get("manifest") or {},
    }
