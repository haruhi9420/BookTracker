"""
USB-COM 硬體條碼掃描槍引擎（core/barcode_scanner.py）
============================================================
專為 Cino FuzzyScan F680-GSU（USB VID_1FBB / PID_3600，Windows 11 原生 COM 序列埠）
與所有相容 USB-COM / CDC 條碼掃描槍設計：
  - 自動偵測 Cino (VID=0x1FBB) 裝置並連線（免手動找埠號，也支援手動指定 COM 埠）
  - 支援熱插拔自動重連（拔掉再插回 3 秒內自動恢復監聽）
  - 背景獨立運作：不搶鍵盤焦點、完全不受中文注音輸入法干擾！
  - 同時相容前端 HID 鍵盤模式與手機／鏡頭掃碼
"""

from __future__ import annotations

import re
import threading
import time
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from core.config import load_config
from core.logger import ActionLogger, get_action_logger

CINO_VID = 0x1FBB
CINO_PIDS = {0x3600, 0x3601, 0x3602}

_BARCODE_RE = re.compile(r"([0-9]{13}|[0-9]{9}[0-9Xx])")


def list_serial_ports() -> List[Dict[str, Any]]:
    """列舉目前電腦所有可用 COM 序列埠，並自動標示是否為 Cino FuzzyScan 條碼機。"""
    try:
        from serial.tools import list_ports
    except ImportError:
        return []

    ports: List[Dict[str, Any]] = []
    for p in list_ports.comports():
        vid = getattr(p, "vid", None)
        pid = getattr(p, "pid", None)
        desc = str(getattr(p, "description", "") or "")
        hwid = str(getattr(p, "hwid", "") or "")
        is_cino = (vid == CINO_VID) or ("VID_1FBB" in hwid.upper()) or ("CINO" in desc.upper())
        is_usb_serial = ("USB" in desc.upper()) or ("USB" in hwid.upper())
        ports.append({
            "device": p.device,
            "description": desc,
            "hwid": hwid,
            "vid": f"{vid:04X}" if vid is not None else "",
            "pid": f"{pid:04X}" if pid is not None else "",
            "is_cino": is_cino,
            "is_usb_serial": is_usb_serial,
        })
    # 優先將 Cino 條碼槍排在最前面，其次其他 USB 序列裝置
    ports.sort(key=lambda x: (0 if x["is_cino"] else (1 if x["is_usb_serial"] else 2), x["device"]))
    return ports


def extract_barcode_digits(raw: str) -> str:
    """從條碼槍原始訊號抽出合法 13 碼（978/979/471 等 EAN-13）或 10 碼 ISBN。"""
    cleaned = re.sub(r"[^0-9Xx]", "", str(raw or "")).upper()
    if len(cleaned) in (10, 13):
        return cleaned
    m = _BARCODE_RE.search(cleaned)
    return m.group(1).upper() if m else ""


class HardwareBarcodeScanner:
    """背景監聽 Cino F680 / USB-COM 條碼掃描槍，支援熱插拔與即時回呼處理。"""

    def __init__(
        self,
        on_scan: Callable[[str, str], Dict[str, Any]],
        logger: Optional[ActionLogger] = None,
    ):
        self._on_scan = on_scan
        self._logger = logger or get_action_logger()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.RLock()
        self._connected = False
        self._connected_port = ""
        self._connected_desc = ""
        self._last_error = ""
        self._recent_scans: List[Dict[str, Any]] = []
        self._last_code = ""
        self._last_code_ts = 0.0
        self._pyserial_available = self._check_pyserial()

    @staticmethod
    def _check_pyserial() -> bool:
        try:
            import serial  # noqa: F401
            return True
        except ImportError:
            return False

    def start(self) -> None:
        if not self._pyserial_available:
            self._last_error = "未安裝 pyserial 套件，USB-COM 硬體監聽未啟用"
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="BT-BarcodeScanner")
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()

    def record_scan_result(self, entry: Dict[str, Any]) -> None:
        with self._lock:
            scan_id = entry.get("scan_id")
            if scan_id:
                for i, old in enumerate(self._recent_scans):
                    if old.get("scan_id") == scan_id:
                        self._recent_scans[i] = entry
                        return
            self._recent_scans.insert(0, entry)
            if len(self._recent_scans) > 80:
                self._recent_scans = self._recent_scans[:80]

    def patch_scan_result(self, scan_id: str, updates: Dict[str, Any]) -> bool:
        if not scan_id:
            return False
        with self._lock:
            for i, old in enumerate(self._recent_scans):
                if old.get("scan_id") == scan_id:
                    updated = dict(old)
                    updated.update(updates)
                    self._recent_scans[i] = updated
                    return True
        return False

    def get_recent_scans(self, limit: int = 30) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._recent_scans[:limit])

    def clear_recent_scans(self) -> None:
        with self._lock:
            self._recent_scans = []

    def _pick_target_port(self, cfg_bs: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        ports = list_serial_ports()
        if not ports:
            return None
        preferred = str(cfg_bs.get("com_port") or "AUTO").strip().upper()
        if preferred and preferred != "AUTO":
            for p in ports:
                if p["device"].upper() == preferred:
                    return p
            return None
        if cfg_bs.get("auto_detect_cino", True):
            for p in ports:
                if p["is_cino"]:
                    return p
        for p in ports:
            if p["is_usb_serial"]:
                return p
        return None

    def _handle_raw_barcode(self, raw_text: str, source: str) -> None:
        code = extract_barcode_digits(raw_text)
        if not code:
            return
        # 1.2 秒防抖（避免重複送訊號）
        now_m = time.monotonic()
        with self._lock:
            if code == self._last_code and (now_m - self._last_code_ts) < 1.2:
                return
            self._last_code = code
            self._last_code_ts = now_m

        self._logger.info("BARCODE", "barcode.received", f"收到硬體條碼：{code}（來源：{source}）")
        try:
            res = self._on_scan(code, source)
            if isinstance(res, dict):
                self.record_scan_result(res)
        except Exception as exc:
            self._logger.error("BARCODE", "barcode.process_error", f"處理條碼 {code} 失敗：{exc}")
            self.record_scan_result({
                "ts": datetime.now().strftime("%H:%M:%S"),
                "barcode": code,
                "source": source,
                "status": "error",
                "message": f"處理失敗：{exc}",
            })

    def _loop(self) -> None:
        import serial

        was_logged_missing = False
        while not self._stop_event.is_set():
            cfg = load_config()
            bs_cfg = cfg.get("barcode_scanner") or {}
            if not bs_cfg.get("enabled", True):
                with self._lock:
                    self._connected = False
                    self._connected_port = ""
                self._stop_event.wait(2.5)
                continue

            target = self._pick_target_port(bs_cfg)
            if not target:
                with self._lock:
                    self._connected = False
                    self._connected_port = ""
                    self._connected_desc = ""
                if not was_logged_missing:
                    was_logged_missing = True
                self._stop_event.wait(3.0)
                continue

            port_name = target["device"]
            baud = int(bs_cfg.get("baudrate") or 9600)
            label = f"Cino FuzzyScan ({port_name})" if target["is_cino"] else f"USB-COM ({port_name})"
            try:
                ser = serial.Serial(port=port_name, baudrate=baud, timeout=0.15)
            except Exception as exc:
                with self._lock:
                    self._connected = False
                    self._connected_port = ""
                    self._last_error = str(exc)
                self._stop_event.wait(3.5)
                continue

            was_logged_missing = False
            with self._lock:
                self._connected = True
                self._connected_port = port_name
                self._connected_desc = label
                self._last_error = ""
            self._logger.success(
                "BARCODE",
                "barcode.connected",
                f"已自動連線硬體條碼掃描槍：{label}",
                f"HWID: {target.get('hwid', '')}｜Baudrate: {baud}",
            )

            buf = bytearray()
            last_rx = 0.0
            try:
                while not self._stop_event.is_set():
                    cfg_now = load_config().get("barcode_scanner") or {}
                    if not cfg_now.get("enabled", True):
                        break
                    pref_now = str(cfg_now.get("com_port") or "AUTO").strip().upper()
                    if pref_now != "AUTO" and pref_now != port_name.upper():
                        break

                    chunk = ser.read(64)
                    if chunk:
                        buf.extend(chunk)
                        last_rx = time.monotonic()
                        while b"\r" in buf or b"\n" in buf:
                            idx_r = buf.find(b"\r")
                            idx_n = buf.find(b"\n")
                            cut = min(x for x in (idx_r, idx_n) if x >= 0)
                            line_bytes = bytes(buf[:cut])
                            del buf[: cut + 1]
                            text = line_bytes.decode("ascii", errors="ignore").strip()
                            if text:
                                self._handle_raw_barcode(text, label)
                    elif buf and (time.monotonic() - last_rx) >= 0.2:
                        # 支援未設結尾換行字元（無 CR/LF）的掃描槍，靜默 200ms 視同完整一筆條碼
                        text = bytes(buf).decode("ascii", errors="ignore").strip()
                        buf.clear()
                        if text:
                            self._handle_raw_barcode(text, label)
            except Exception as exc:
                with self._lock:
                    self._last_error = str(exc)
                self._logger.warn("BARCODE", "barcode.disconnected", f"條碼掃描槍 {label} 連線中斷（將在重新插上後自動重連）：{exc}")
            finally:
                try:
                    ser.close()
                except Exception:
                    pass
                with self._lock:
                    self._connected = False
                    self._connected_port = ""
                self._stop_event.wait(1.5)

    def get_status(self) -> Dict[str, Any]:
        ports = list_serial_ports()
        with self._lock:
            return {
                "pyserial_available": self._pyserial_available,
                "connected": self._connected,
                "port": self._connected_port,
                "device_label": self._connected_desc,
                "last_error": self._last_error,
                "available_ports": ports,
                "recent_count": len(self._recent_scans),
            }
