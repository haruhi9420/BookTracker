"""
資料匯出、每日 SQLite 精簡快照與 Google Drive 分塊加密備份服務（core/export_service.py，v4.14.0）：
- 每日自動產出精簡 SQLite 快照（排除 ephemeral kv 如 latest_fetch / enrich_cache），絕不含 config.json 密鑰
- 本機保留最新 N 份（預設 7 份）於 data/backups/BookTracker_DB_YYYY-MM-DD.db.zip（或 .btenc）
- 支援選配密碼加密（標準零外掛 PBKDF2-HMAC-SHA256 + SHA256-CTR + Encrypt-then-MAC 認證加密，防竄改）
- 支援透過 GAS DriveApp 上傳至 Google Drive「BookTracker_Backups」（超過 4 MB 自動分塊上傳，保留 30 份）
"""

from __future__ import annotations

from datetime import datetime
import hashlib
import hmac
import os
from pathlib import Path
import sqlite3
import tempfile
import zipfile
from typing import Any, Dict, List, Optional

from core.db.connection import get_db_path
from core.paths import get_data_dir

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


def create_slim_sqlite_backup(
    *,
    db_path: Optional[Path] = None,
    backups_dir: Optional[Path] = None,
    local_keep_count: int = 7,
    encrypt_password: str = "",
    date_tag: str = "",
) -> Dict[str, Any]:
    """
    安全產出精簡 SQLite 壓縮快照（排除 latest_fetch 等暫存快取、不含 config.json 密鑰）：
    - 使用 SQLite online backup API 複製一份一致副本 → 刪除 ephemeral kv → VACUUM 瘦身 → 壓縮為 .db.zip
    - 若提供 encrypt_password，再包一層認證加密輸出為 .db.zip.btenc
    - 自動依 local_keep_count 淘汰過舊本機備份檔
    """
    src_db = Path(db_path) if db_path is not None else get_db_path()
    if not src_db.exists():
        return {"ok": False, "error": f"找不到資料庫檔案：{src_db}"}

    bdir = Path(backups_dir) if backups_dir is not None else get_backups_dir()
    bdir.mkdir(parents=True, exist_ok=True)
    day_str = str(date_tag or "").strip() or datetime.now().strftime("%Y-%m-%d")

    with tempfile.TemporaryDirectory(prefix="bt_db_bak_") as td:
        tmp_db = Path(td) / "booktracker_slim.db"
        # 1. Online consistent backup (safe under WAL mode)
        src_conn = sqlite3.connect(str(src_db), timeout=15.0)
        dst_conn = sqlite3.connect(str(tmp_db))
        try:
            src_conn.backup(dst_conn)
        finally:
            src_conn.close()
            dst_conn.close()

        # 2. Strip ephemeral cache rows & VACUUM to slim size
        slim_conn = sqlite3.connect(str(tmp_db))
        try:
            tables = {
                row[0]
                for row in slim_conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            if "kv" in tables:
                placeholders = ",".join("?" for _ in EPHEMERAL_KV_KEYS)
                slim_conn.execute(f"DELETE FROM kv WHERE key IN ({placeholders})", EPHEMERAL_KV_KEYS)
                slim_conn.commit()
            slim_conn.execute("VACUUM")
            slim_conn.commit()
        finally:
            slim_conn.close()

        slim_db_bytes = tmp_db.stat().st_size
        tmp_zip = Path(td) / f"BookTracker_DB_{day_str}.db.zip"
        with zipfile.ZipFile(tmp_zip, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            zf.write(tmp_db, arcname="booktracker.db")

        raw_zip_bytes = tmp_zip.read_bytes()

    encrypted = bool(str(encrypt_password or "").strip())
    if encrypted:
        final_bytes = encrypt_backup_bytes(raw_zip_bytes, encrypt_password)
        filename = f"BookTracker_DB_{day_str}.db.zip.btenc"
    else:
        final_bytes = raw_zip_bytes
        filename = f"BookTracker_DB_{day_str}.db.zip"

    dest_path = bdir / filename
    tmp_out = bdir / f".{filename}.tmp"
    tmp_out.write_bytes(final_bytes)
    tmp_out.replace(dest_path)

    pruned = prune_local_backups(bdir, keep_count=max(1, int(local_keep_count or 7)))
    return {
        "ok": True,
        "filename": filename,
        "file_path": str(dest_path),
        "source_db_bytes": src_db.stat().st_size,
        "slim_db_bytes": slim_db_bytes,
        "size_bytes": len(final_bytes),
        "encrypted": encrypted,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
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
        [
            p
            for p in bdir.iterdir()
            if p.is_file()
            and p.name.startswith("BookTracker_DB_")
            and (p.name.endswith(".db.zip") or p.name.endswith(".db.zip.btenc"))
        ],
        key=lambda p: (p.name, p.stat().st_mtime_ns),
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


def restore_backup_to_path(
    backup_file: Path,
    target_db_path: Path,
    *,
    password: str = "",
) -> Dict[str, Any]:
    """從 .db.zip 或加密的 .db.zip.btenc 解壓縮／解密還原 SQLite 資料庫至目標路徑。"""
    src = Path(backup_file)
    if not src.exists():
        return {"ok": False, "error": f"找不到備份檔：{src}"}
    raw = src.read_bytes()
    if src.name.endswith(".btenc") or raw.startswith(_ENC_MAGIC):
        zip_bytes = decrypt_backup_bytes(raw, password)
    else:
        zip_bytes = raw

    with tempfile.TemporaryDirectory(prefix="bt_db_restore_") as td:
        zpath = Path(td) / "restore.zip"
        zpath.write_bytes(zip_bytes)
        with zipfile.ZipFile(zpath, "r") as zf:
            if "booktracker.db" not in zf.namelist():
                return {"ok": False, "error": "備份壓縮檔內缺少 booktracker.db"}
            extracted = Path(td) / "booktracker.db"
            extracted.write_bytes(zf.read("booktracker.db"))
        # 驗證 SQLite 完整性
        chk = sqlite3.connect(str(extracted))
        try:
            res = chk.execute("PRAGMA integrity_check").fetchone()
            if not res or str(res[0]).lower() != "ok":
                return {"ok": False, "error": "備份資料庫完整性檢查失敗"}
        finally:
            chk.close()

        target_db_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_dst = target_db_path.with_suffix(".db.restoring")
        tmp_dst.write_bytes(extracted.read_bytes())
        tmp_dst.replace(target_db_path)

    return {"ok": True, "restored_path": str(target_db_path), "size_bytes": target_db_path.stat().st_size}


def run_daily_backup_pipeline(
    *,
    gas_client: Any = None,
    cfg: Optional[Dict[str, Any]] = None,
    db_path: Optional[Path] = None,
    backups_dir: Optional[Path] = None,
    upload_to_drive: bool = True,
) -> Dict[str, Any]:
    """完整執行本機精簡快照 ＋ 選配加密 ＋ Google Drive 分塊備份（留存本機 7 份／Drive 30 份）。"""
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
    }
