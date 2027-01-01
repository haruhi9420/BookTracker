"""
多區永久圖庫管理中心（core/media_vault.py，v5.1.12 統一收容架構）：
- 分離四大實體目錄，落實素材依功能分群與隱私實體隔離（架構紅線 #7）：
  1. covers             → data/covers/                     （書籍封面永久 WebP，向下相容 cover_vault.py）
  2. creators           → data/media/creators/             （🎨 創作者自訂頭像與背景橫幅 WebP）
  3. collection_public  → data/media/collection_public/    （🌐 可公開簽名／收藏實拍圖）
  4. collection_private → data/media/collection_private/   （🔒 不可公開私密簽名實拍圖，公開展示與分享包物理隔離）
"""

from __future__ import annotations

import hashlib
from io import BytesIO
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image

from core.cover_vault import get_covers_dir
from core.paths import get_data_dir


def _convert_image_bytes_to_webp(image_bytes: bytes, *, max_width: int = 1280, quality: int = 86) -> bytes:
    if not image_bytes:
        return b""
    try:
        with Image.open(BytesIO(image_bytes)) as img:
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGB")
            w, h = img.size
            if max_width > 0 and w > max_width:
                nh = max(1, int(round(h * (max_width / float(w)))))
                img = img.resize((max_width, nh), Image.Resampling.LANCZOS)
            out = BytesIO()
            img.save(out, format="WEBP", quality=quality, method=4)
            return out.getvalue()
    except Exception:
        return b""

VALID_ZONES = ("covers", "creators", "collection_public", "collection_private")
_SAFE_KEY_RE = re.compile(r"^[A-Za-z0-9._\-]{1,120}$")


def get_media_root(data_dir: Optional[Path] = None) -> Path:
    base = Path(data_dir) if data_dir is not None else get_data_dir()
    p = base / "media"
    p.mkdir(parents=True, exist_ok=True)
    return p


def get_zone_dir(zone: str, data_dir: Optional[Path] = None) -> Path:
    z = str(zone or "covers").strip().lower()
    if z not in VALID_ZONES:
        raise ValueError(f"無效的媒體分區：{zone}")
    if z == "covers":
        if data_dir is not None:
            p = Path(data_dir) / "covers"
            p.mkdir(parents=True, exist_ok=True)
            return p
        return get_covers_dir()
    p = get_media_root(data_dir) / z
    p.mkdir(parents=True, exist_ok=True)
    return p


def sanitize_media_key(raw_key: str) -> str:
    k = Path(str(raw_key or "")).name.strip()
    if not k or not _SAFE_KEY_RE.match(k):
        raise ValueError("無效的媒體檔名鍵值")
    return k


def save_media_image(
    zone: str,
    image_bytes: bytes,
    *,
    preferred_key: str = "",
    data_dir: Optional[Path] = None,
    max_width: int = 1280,
) -> Dict[str, Any]:
    """將圖片標準化轉為 WebP 並寫入指定實體分區目錄（covers / collection_public / collection_private）。"""
    z_dir = get_zone_dir(zone, data_dir=data_dir)
    webp_bytes = _convert_image_bytes_to_webp(image_bytes, max_width=max_width)
    if not webp_bytes:
        raise ValueError("圖片格式無法辨識或檔案已損毀")
    if preferred_key:
        base_k = sanitize_media_key(preferred_key)
        if not base_k.lower().endswith(".webp"):
            base_k = f"{base_k}.webp"
    else:
        digest = hashlib.sha256(webp_bytes).hexdigest()[:16]
        base_k = f"m_{digest}.webp"
    dest = z_dir / base_k
    tmp = z_dir / f".{base_k}.tmp"
    tmp.write_bytes(webp_bytes)
    tmp.replace(dest)
    return {
        "ok": True,
        "zone": zone,
        "media_key": base_k,
        "size_bytes": len(webp_bytes),
        "path": str(dest),
    }


def resolve_media_path(
    zone: str,
    media_key: str,
    *,
    public_display_mode: bool = False,
    data_dir: Optional[Path] = None,
) -> Optional[Path]:
    """安全解析分區內圖片路徑；公開展示模式下嚴格封鎖 collection_private 存取。"""
    z = str(zone or "covers").strip().lower()
    if z not in VALID_ZONES:
        return None
    if public_display_mode and z == "collection_private":
        return None
    try:
        safe_k = sanitize_media_key(media_key)
    except ValueError:
        return None
    p = get_zone_dir(z, data_dir=data_dir) / safe_k
    if p.exists() and p.is_file():
        return p
    return None


def move_media_between_privacy_zones(
    media_key: str,
    *,
    from_zone: str,
    to_zone: str,
    data_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """切換簽名「🌐 可公開 ↔ 🔒 不可公開」時，同步搬移實拍圖檔落實實體目錄隔離。"""
    if from_zone not in ("collection_public", "collection_private") or to_zone not in (
        "collection_public",
        "collection_private",
    ):
        raise ValueError("僅支援在 collection_public 與 collection_private 之間搬移")
    safe_k = sanitize_media_key(media_key)
    if from_zone == to_zone:
        return {"ok": True, "moved": False, "zone": to_zone, "media_key": safe_k}
    src = get_zone_dir(from_zone, data_dir=data_dir) / safe_k
    dst = get_zone_dir(to_zone, data_dir=data_dir) / safe_k
    if not src.exists():
        return {"ok": False, "moved": False, "error": f"找不到原始圖檔：{safe_k}"}
    src.replace(dst)
    return {"ok": True, "moved": True, "from_zone": from_zone, "to_zone": to_zone, "media_key": safe_k}


def get_media_vault_stats(
    *,
    include_private: bool = True,
    data_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    zones_to_scan: Tuple[str, ...] = VALID_ZONES if include_private else ("covers", "creators", "collection_public")
    stats: Dict[str, Dict[str, Any]] = {}
    total_files = 0
    total_bytes = 0
    for z in zones_to_scan:
        d = get_zone_dir(z, data_dir=data_dir)
        files = [p for p in d.iterdir() if p.is_file() and not p.name.startswith(".")]
        sz = sum(p.stat().st_size for p in files)
        stats[z] = {
            "dir": str(d),
            "count": len(files),
            "size_bytes": sz,
            "size_mb": round(sz / (1024.0 * 1024.0), 3),
        }
        total_files += len(files)
        total_bytes += sz
    return {
        "zones": stats,
        "total_files": total_files,
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / (1024.0 * 1024.0), 3),
        "private_included": include_private,
    }


def list_exportable_public_media(data_dir: Optional[Path] = None) -> List[Path]:
    """乾淨分享包專用：僅列出可公開分區圖片（含 covers / creators / collection_public），物理排除 collection_private。"""
    out: List[Path] = []
    for z in ("covers", "creators", "collection_public"):
        d = get_zone_dir(z, data_dir=data_dir)
        for p in sorted(d.iterdir()):
            if p.is_file() and not p.name.startswith("."):
                out.append(p)
    return out
