"""
本機離線條碼圖片解碼器（core/barcode_decoder.py，v5.1.18）：
- 專供 Telegram Bot 拍照查書使用：使用者於 Telegram 傳送實體書條碼照片時，免額外 C++ DLL，
  直接使用內建純 Pillow 多掃描線 EAN-13 / ISBN-13 解碼器解析條碼（若環境另裝 zxingcpp / pyzbar 亦自動優先加速）。
- 支援旋轉 90° 直拍條碼、多閾值自適應二值化、3 列平均抗噪與嚴格 EAN-13 / ISBN-13 校驗碼驗證。
"""

from __future__ import annotations

import io
from collections import Counter
from typing import Dict, List, Optional, Tuple

# 標準 EAN-13 條碼 7-module 寬度模式（4 個交替條空寬度，總和恆為 7）
# L / G 碼皆為：白、黑、白、黑（W, B, W, B）；R 碼為：黑、白、黑、白（B, W, B, W）
_L_PATTERNS: Dict[Tuple[int, int, int, int], int] = {
    (3, 2, 1, 1): 0,
    (2, 2, 2, 1): 1,
    (2, 1, 2, 2): 2,
    (1, 4, 1, 1): 3,
    (1, 1, 3, 2): 4,
    (1, 2, 3, 1): 5,
    (1, 1, 1, 4): 6,
    (1, 3, 1, 2): 7,
    (1, 2, 1, 3): 8,
    (3, 1, 1, 2): 9,
}

_G_PATTERNS: Dict[Tuple[int, int, int, int], int] = {
    (1, 1, 2, 3): 0,
    (1, 2, 2, 2): 1,
    (2, 2, 1, 2): 2,
    (1, 1, 4, 1): 3,
    (2, 3, 1, 1): 4,
    (1, 3, 2, 1): 5,
    (4, 1, 1, 1): 6,
    (2, 1, 3, 1): 7,
    (3, 1, 2, 1): 8,
    (2, 1, 1, 3): 9,
}

# R 碼的 (B, W, B, W) 寬度與 L 碼數值完全一致
_R_PATTERNS: Dict[Tuple[int, int, int, int], int] = dict(_L_PATTERNS)

# 首位數字由左側 6 碼的 L/G 奇偶序列決定
_FIRST_DIGIT_BY_PARITY: Dict[str, int] = {
    "LLLLLL": 0,
    "LLGLGG": 1,
    "LLGGLG": 2,
    "LLGGGL": 3,
    "LGLLGG": 4,
    "LGGLLG": 5,
    "LGGGLL": 6,
    "LGLGLG": 7,
    "LGLGGL": 8,
    "LGGLGL": 9,
}

_LG_TABLE: List[Tuple[Tuple[int, int, int, int], str, int]] = (
    [(pat, "L", d) for pat, d in _L_PATTERNS.items()]
    + [(pat, "G", d) for pat, d in _G_PATTERNS.items()]
)
_R_TABLE: List[Tuple[Tuple[int, int, int, int], int]] = list(_R_PATTERNS.items())


def is_valid_ean13(code: str) -> bool:
    """驗證 13 碼數字是否符合標準 EAN-13 / ISBN-13 校驗碼公式。"""
    s = "".join(ch for ch in str(code or "") if ch.isdigit())
    if len(s) != 13:
        return False
    total = 0
    for idx, ch in enumerate(s[:12]):
        w = 1 if idx % 2 == 0 else 3
        total += int(ch) * w
    check = (10 - (total % 10)) % 10
    return check == int(s[12])


def _best_lg_digit(runs4: Tuple[float, float, float, float]) -> Optional[Tuple[str, int, float]]:
    total = sum(runs4)
    if total <= 0:
        return None
    norm = tuple(r * 7.0 / total for r in runs4)
    best_err = 999.0
    best_p = ""
    best_d = -1
    for pat, parity, digit in _LG_TABLE:
        err = sum(abs(norm[i] - pat[i]) for i in range(4))
        if err < best_err:
            best_err = err
            best_p = parity
            best_d = digit
    if best_err > 1.45:
        return None
    return best_p, best_d, best_err


def _best_r_digit(runs4: Tuple[float, float, float, float]) -> Optional[Tuple[int, float]]:
    total = sum(runs4)
    if total <= 0:
        return None
    norm = tuple(r * 7.0 / total for r in runs4)
    best_err = 999.0
    best_d = -1
    for pat, digit in _R_TABLE:
        err = sum(abs(norm[i] - pat[i]) for i in range(4))
        if err < best_err:
            best_err = err
            best_d = digit
    if best_err > 1.45:
        return None
    return best_d, best_err


def _extract_runs(bits: List[int]) -> List[Tuple[int, int]]:
    """將二值化掃描線（1=黑條, 0=白空）壓縮為 (bit_val, length) 游程清單。"""
    if not bits:
        return []
    runs: List[Tuple[int, int]] = []
    cur = bits[0]
    cnt = 1
    for b in bits[1:]:
        if b == cur:
            cnt += 1
        else:
            runs.append((cur, cnt))
            cur = b
            cnt = 1
    runs.append((cur, cnt))
    return runs


def _decode_runs_ean13(runs: List[Tuple[int, int]]) -> List[str]:
    """在游程清單中滑動搜尋所有合法 EAN-13（含正向與反向掃描）。"""
    found: List[str] = []
    n = len(runs)
    if n < 59:
        return found

    for direction in (1, -1):
        seq = runs if direction == 1 else list(reversed(runs))
        for i in range(0, len(seq) - 58):
            # 起始保護符必須是 黑-白-黑（1, 0, 1）且三段寬度接近
            if seq[i][0] != 1:
                continue
            g0, g1, g2 = seq[i][1], seq[i + 1][1], seq[i + 2][1]
            mod = (g0 + g1 + g2) / 3.0
            if mod < 0.8:
                continue
            if max(abs(g0 - mod), abs(g1 - mod), abs(g2 - mod)) > max(1.1, mod * 0.75):
                continue

            # 檢查總寬度是否接近 95 modules（允許 ±20% 鏡頭透視誤差）
            window = seq[i : i + 59]
            total_px = sum(w for _, w in window)
            est_mod = total_px / 95.0
            if est_mod < 0.8 or abs(mod - est_mod) > max(1.2, est_mod * 0.55):
                continue

            # 驗證中央保護符（索引 27..31：白-黑-白-黑-白，各 1 module）
            mid = [window[k][1] for k in range(27, 32)]
            if any(abs(m - est_mod) > max(1.3, est_mod * 0.85) for m in mid):
                continue

            # 驗證結尾保護符（索引 56..58：黑-白-黑，各 1 module）
            end = [window[k][1] for k in range(56, 59)]
            if any(abs(e - est_mod) > max(1.3, est_mod * 0.85) for e in end):
                continue

            # 解碼左側 6 碼（索引 3..26）
            parities: List[str] = []
            left_digits: List[int] = []
            ok = True
            for d_idx in range(6):
                base = 3 + d_idx * 4
                r4 = (
                    float(window[base][1]),
                    float(window[base + 1][1]),
                    float(window[base + 2][1]),
                    float(window[base + 3][1]),
                )
                res_lg = _best_lg_digit(r4)
                if res_lg is None:
                    ok = False
                    break
                parities.append(res_lg[0])
                left_digits.append(res_lg[1])
            if not ok:
                continue

            first_digit = _FIRST_DIGIT_BY_PARITY.get("".join(parities))
            if first_digit is None:
                continue

            # 解碼右側 6 碼（索引 32..55）
            right_digits: List[int] = []
            for d_idx in range(6):
                base = 32 + d_idx * 4
                r4 = (
                    float(window[base][1]),
                    float(window[base + 1][1]),
                    float(window[base + 2][1]),
                    float(window[base + 3][1]),
                )
                res_r = _best_r_digit(r4)
                if res_r is None:
                    ok = False
                    break
                right_digits.append(res_r[0])
            if not ok:
                continue

            code = str(first_digit) + "".join(str(x) for x in left_digits) + "".join(str(x) for x in right_digits)
            if is_valid_ean13(code):
                found.append(code)
    return found


def _scan_grayscale_image(gray_img: Any, votes: Counter) -> None:
    """對單一方向灰階 Pillow Image 進行多掃描線、多閾值 EAN-13 偵測。"""
    w, h = gray_img.size
    if w < 95 or h < 8:
        return
    px = list(gray_img.get_flattened_data() if hasattr(gray_img, "get_flattened_data") else gray_img.getdata())

    # 取約 24 條均勻分佈掃描線（避開最邊緣 5%）
    step = max(1, int(h * 0.9 / 24))
    y_start = max(1, int(h * 0.05))
    y_end = min(h - 2, int(h * 0.95))

    for y in range(y_start, y_end + 1, step):
        # 3 列垂直平均有效降低手機拍照雜訊
        row_prev = px[(y - 1) * w : y * w]
        row_cur = px[y * w : (y + 1) * w]
        row_next = px[(y + 1) * w : (y + 2) * w]
        line = [(row_prev[x] + row_cur[x] + row_next[x]) // 3 for x in range(w)]

        mn = min(line)
        mx = max(line)
        if mx - mn < 28:
            continue
        # 使用 3 個動態閾值（涵蓋偏亮反光與偏暗陰影照片）
        mid = (mn + mx) / 2.0
        span = mx - mn
        thresholds = (mid, mn + span * 0.40, mn + span * 0.60)
        for thr in thresholds:
            bits = [1 if v < thr else 0 for v in line]
            runs = _extract_runs(bits)
            if len(runs) < 59:
                continue
            for code in _decode_runs_ean13(runs):
                votes[code] += 1


def _try_optional_native_decoders(image_bytes: bytes) -> List[str]:
    """若執行環境額外裝有 zxingcpp 或 pyzbar，先以原生加速解碼；否則安全退回純 Pillow 解碼。"""
    results: List[str] = []
    try:
        import zxingcpp  # type: ignore
        from PIL import Image, ImageOps

        im = ImageOps.exif_transpose(Image.open(io.BytesIO(image_bytes)))
        for res in zxingcpp.read_barcodes(im):
            txt = "".join(ch for ch in str(getattr(res, "text", "") or "") if ch.isdigit())
            if len(txt) == 13 and is_valid_ean13(txt) and txt not in results:
                results.append(txt)
        if results:
            return results
    except Exception:
        pass
    try:
        from pyzbar.pyzbar import decode as zbar_decode  # type: ignore
        from PIL import Image, ImageOps

        im = ImageOps.exif_transpose(Image.open(io.BytesIO(image_bytes)))
        for obj in zbar_decode(im):
            txt = "".join(ch for ch in obj.data.decode("utf-8", errors="ignore") if ch.isdigit())
            if len(txt) == 13 and is_valid_ean13(txt) and txt not in results:
                results.append(txt)
        if results:
            return results
    except Exception:
        pass
    return results


def decode_ean13_from_image_bytes(image_bytes: bytes) -> List[str]:
    """
    從 PNG/JPEG/WEBP 圖片位元組中離線解出合法 EAN-13 / ISBN-13 條碼清單（ISBN 978/979 優先排序）。
    """
    if not image_bytes:
        return []
    native = _try_optional_native_decoders(image_bytes)
    if native:
        native.sort(key=lambda c: (0 if c.startswith(("978", "979")) else 1, c))
        return native

    try:
        from PIL import Image, ImageOps
    except ImportError:
        return []

    try:
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(image_bytes))).convert("L")
    except Exception:
        return []

    # 限制最大邊長 1200px 兼顧條碼細度與速度
    max_side = max(im.size)
    if max_side > 1200:
        scale = 1200.0 / max_side
        im = im.resize((max(100, int(im.width * scale)), max(100, int(im.height * scale))))

    votes: Counter = Counter()
    _scan_grayscale_image(im, votes)
    # 若橫向沒掃到 ISBN，再試旋轉 90°（直拿手機拍直式書背條碼）
    if not any(c.startswith(("978", "979")) for c in votes):
        im_rot = im.rotate(90, expand=True)
        _scan_grayscale_image(im_rot, votes)

    if not votes:
        return []

    ranked = sorted(
        votes.keys(),
        key=lambda c: (0 if c.startswith(("978", "979")) else 1, -votes[c], c),
    )
    return ranked


def extract_best_isbn_from_image_bytes(image_bytes: bytes) -> str:
    """回傳圖片中最可信的單一 ISBN-13（優先 978/979，其次其他合法 EAN-13；查無回傳空字串）。"""
    codes = decode_ean13_from_image_bytes(image_bytes)
    return codes[0] if codes else ""
