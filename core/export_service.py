"""
資料匯出、每日 SQLite＋個人圖片精簡快照、選擇性備份匯出與一鍵智慧恢復服務（core/export_service.py，v5.1.13）：
- 每次打包自動內嵌 `backup_manifest.json` 資料結構描述檔（含 Schema 版本、內容結構與分區對照表），完全向下相容舊版純 DB 備份
- 每日自動備份預設含核心資料庫（排除暫存快取、絕不含 config.json 密鑰）＋ 個人珍貴上傳圖片（創作者頭像／橫幅、簽名實拍圖、手動自訂書封）
- 支援自訂勾選匯出（資料庫／個人圖片／全部書封快取）與一鍵智慧恢復（還原前自動備份現有 DB 至 data/backups/db/）
- 支援認證加密（PBKDF2-HMAC-SHA256 + SHA256-CTR + Encrypt-then-MAC）與 Google Drive 自動分塊上傳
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
from core.paths import get_data_dir

BACKUP_MANIFEST_NAME = "backup_manifest.json"
BACKUP_BUNDLE_SCHEMA = "booktracker_backup_bundle_v2"

EPHEMERAL_KV_KEYS = (
    "latest_fetch",
    "enrich_cache",
    "books_com_enrich_cache",
    "scraper_last_raw",
)

_ENC_MAGIC = b"BTENC1\x00\x00"  # 8 bytes
_SALT_LEN = 16
_NONCE_LEN = 16
_MAC_LEN = 32
_PBKDF2_ITERS = 200_000


def get_backups_dir(data_dir: Optional[Path] = None) -> Path:
    base = Path(data_dir) if data_dir is not None else get_data_dir()
    d = base / "backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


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
        (name.startswith("BookTracker_DB_") or name.startswith("BookTracker_Backup_"))
        and (name.endswith(".db.zip") or name.endswith(".db.zip.btenc") or name.endswith(".zip") or name.endswith(".btenc"))
    )


def create_slim_sqlite_backup(
    *,
    db_path: Optional[Path] = None,
    backups_dir: Optional[Path] = None,
    data_dir: Optional[Path] = None,
    local_keep_count: int = 7,
    encrypt_password: str = "",
    date_tag: str = "",
    include_db: bool = True,
    include_personal_media: bool = True,
    include_private_media: bool = True,
    include_all_covers: bool = False,
    filename_prefix: str = "BookTracker_DB_",
    prune_old: bool = True,
) -> Dict[str, Any]:
    """
    安全產出標準備份包（內嵌 `backup_manifest.json` 資料結構描述檔，絕不含 config.json 密鑰）：
    - include_db: 精簡 SQLite 副本（排除暫存快取並 VACUUM）
    - include_personal_media: 納入 `data/media/creators/`、`collection_public/`、選配 `collection_private/` 與自訂書封
    - include_all_covers: 納入全部 `data/covers/` 書封快取（搬家完整備份）
    - 若提供 encrypt_password，整包認證加密輸出為 `.btenc`
    """
    if not (include_db or include_personal_media or include_all_covers):
        return {"ok": False, "error": "請至少勾選一項要備份的項目（資料庫或圖片檔案）"}

    src_db = Path(db_path) if db_path is not None else get_db_path()
    eff_data_dir = Path(data_dir) if data_dir is not None else src_db.parent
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

                # 若未選「全部書封」，仍自動備份使用者手動上傳替換的 custom_cover_keys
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
                    "personal_media": bool(include_personal_media),
                    "private_media": bool(include_personal_media and include_private_media),
                    "custom_covers": bool(include_personal_media and not include_all_covers and counts["custom_covers"] > 0),
                    "all_covers": bool(include_all_covers),
                },
                "layout": {
                    "database": "booktracker.db",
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

    encrypted = bool(str(encrypt_password or "").strip())
    ext_suffix = ".db.zip.btenc" if encrypted else ".db.zip"
    if filename_prefix != "BookTracker_DB_":
        ext_suffix = ".btenc" if encrypted else ".zip"
    final_bytes = encrypt_backup_bytes(raw_zip_bytes, encrypt_password) if encrypted else raw_zip_bytes
    filename = f"{filename_prefix}{day_str}{ext_suffix}"

    dest_path = bdir / filename
    tmp_out = bdir / f".{filename}.tmp"
    tmp_out.write_bytes(final_bytes)
    tmp_out.replace(dest_path)

    pruned = prune_local_backups(bdir, keep_count=max(1, int(local_keep_count or 7))) if prune_old else []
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


def prune_local_backups(backups_dir: Path, keep_count: int = 7) -> List[str]:
    if not backups_dir.exists():
        return []
    files = sorted(
        [
            p
            for p in backups_dir.iterdir()
            if p.is_file()
            and p.name.startswith("BookTracker_DB_")
            and (p.name.endswith(".db.zip") or p.name.endswith(".db.zip.btenc"))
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
    if not bdir.exists():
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
                counts = {
                    "creators_media": sum(1 for n in names if n.startswith("media/creators/") and not n.endswith("/")),
                    "collection_public": sum(1 for n in names if n.startswith("media/collection_public/") and not n.endswith("/")),
                    "collection_private": sum(1 for n in names if n.startswith("media/collection_private/") and not n.endswith("/")),
                    "custom_covers": sum(1 for n in names if n.startswith("covers_custom/") and not n.endswith("/")),
                    "all_covers": sum(1 for n in names if n.startswith("covers/") and not n.endswith("/")),
                }
                if not has_db and sum(counts.values()) == 0:
                    return {"ok": False, "error": "此壓縮檔內未偵測到 BookTracker 資料庫或圖片素材"}
                return {
                    "ok": True,
                    "filename": filename,
                    "encrypted": is_enc,
                    "schema": manifest.get("schema") or "booktracker_backup_bundle_v1_legacy",
                    "db_schema_version": manifest.get("db_schema_version") or 0,
                    "created_at": manifest.get("created_at") or "",
                    "has_database": has_db,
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
    restore_db: bool = True,
    restore_media: bool = True,
) -> Dict[str, Any]:
    """
    一鍵智慧恢復（依 `backup_manifest.json` 資料結構自動歸位資料庫與所有分區圖片）：
    - 覆寫資料庫前自動先備份現有 DB 至 `data/backups/db/booktracker.db.pre_restore_*.bak`
    - 強制校驗 SQLite `PRAGMA integrity_check == ok` 並升級至最新 Schema 版本
    - 圖片按結構歸位至 `data/media/{creators, collection_public, collection_private}/` 與 `data/covers/`
    """
    zip_bytes, _is_enc = _open_backup_zip_bytes(raw, filename=filename, password=password)
    eff_data_dir = Path(data_dir) if data_dir is not None else target_db_path.parent
    restored_counts: Dict[str, int] = {
        "creators_media": 0,
        "collection_public": 0,
        "collection_private": 0,
        "custom_covers": 0,
        "all_covers": 0,
    }
    restored_db = False
    pre_restore_bak = ""
    manifest: Dict[str, Any] = {}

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
            has_any_media = any(
                (n.startswith("media/") or n.startswith("covers/") or n.startswith("covers_custom/")) and not n.endswith("/")
                for n in names
            )
            if not has_db and not has_any_media:
                return {"ok": False, "error": "備份壓縮檔內缺少 booktracker.db 與任何圖片素材"}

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
                    bak = backup_db_file(target_db_path, f"pre_restore_{datetime.now().strftime('%Y%m%d_%H%M%S')}")
                    pre_restore_bak = str(bak) if bak else ""
                # 清除舊 WAL/SHM 旁掛檔避免與還原後的主 DB 頁碼衝突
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
    restore_db: bool = True,
    restore_media: bool = True,
) -> Dict[str, Any]:
    """從本機 .zip / .db.zip / .btenc 備份檔一鍵還原資料庫與分區圖片（完整向下相容舊版）。"""
    src = Path(backup_file)
    if not src.exists():
        return {"ok": False, "error": f"找不到備份檔：{src}"}
    return restore_backup_bytes(
        src.read_bytes(),
        target_db_path,
        filename=src.name,
        password=password,
        data_dir=data_dir,
        restore_db=restore_db,
        restore_media=restore_media,
    )


def run_daily_backup_pipeline(
    *,
    gas_client: Any = None,
    cfg: Optional[Dict[str, Any]] = None,
    db_path: Optional[Path] = None,
    backups_dir: Optional[Path] = None,
    upload_to_drive: bool = True,
) -> Dict[str, Any]:
    """完整執行本機精簡快照（含個人珍貴圖片與 manifest 資料結構）＋ 選配加密 ＋ Google Drive 分塊備份。"""
    c = cfg or {}
    db_cfg = c.get("drive_backup") or {}
    local_keep = int(db_cfg.get("local_keep_count") or 7)
    drive_keep = int(db_cfg.get("drive_keep_count") or 30)
    folder_name = str(db_cfg.get("folder_name") or "BookTracker_Backups").strip() or "BookTracker_Backups"
    encrypt_pwd = str(c.get("drive_backup_password") or "").strip() if db_cfg.get("encrypt_enabled") else ""

    local_res = create_slim_sqlite_backup(
        db_path=db_path,
        backups_dir=backups_dir,
        local_keep_count=local_keep,
        encrypt_password=encrypt_pwd,
        include_db=True,
        include_personal_media=True,
        include_private_media=True,
        include_all_covers=False,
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

    return {
        "ok": True,
        "local": local_res,
        "drive": drive_res,
        "filename": local_res["filename"],
        "size_bytes": local_res["size_bytes"],
        "encrypted": local_res["encrypted"],
        "created_at": local_res["created_at"],
        "manifest": local_res.get("manifest") or {},
    }
