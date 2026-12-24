"""
BookTracker v4.3.0 [Beta 實驗室] 手機拍照本機三層辨識引擎（core/photo_recognizer.py）
================================================================================
預設關閉，僅於使用者於設定頁主動開啟 Beta 功能開關時啟用：
  第 1 層：條碼／ISBN 偵測（若圖片含條碼或 OCR 掃出 978/979/471 條碼直接精準反查）
  第 2 層：Windows 10/11 原生免費離線 WinRT OCR（繁體中文／日文／英文，免裝龐大模型）
  第 3 層：選配 Gemini Vision API（僅於設定檔填寫 gemini_api_key 時呼叫，專治漫畫花字／同人誌封面）
"""

from __future__ import annotations

import base64
import json
import os
import re
import socket
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

from core.normalizer import normalize_isbn

_NOISE_OCR_RE = re.compile(
    r"(?:NT\$?\s*\d+|定價\s*\d+|特價\s*\d+|制限|限制級|未滿18歲|不得購買|首刷|附錄|限定版|特裝版|完全版|愛藏版|"
    r"KADOKAWA|TONGLI|東立出版社|台灣角川|尖端出版|青文出版|台灣東販|長鴻出版社|BOOK☆WALKER|"
    r"MF文庫J|電擊文庫|GA文庫|富士見|スニーカー文庫|ジャンプ|コミックス|COMICS)",
    re.IGNORECASE,
)


def get_lan_ipv4() -> str:
    """取得本機區網 IPv4（僅供同 Wi-Fi 手機拍照頁產生 QR Code，不對外傳送）。"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.8)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    try:
        host_ip = socket.gethostbyname(socket.gethostname())
        if host_ip and not host_ip.startswith("127."):
            return host_ip
    except Exception:
        pass
    return "127.0.0.1"


def extract_isbn_candidates(text: str) -> List[str]:
    """從文字中擷取 13 碼 ISBN（978/979）或台灣出版條碼（471）。"""
    cleaned = re.sub(r"[\s\-－_]+", "", str(text or ""))
    out: List[str] = []
    for m in re.findall(r"(?:97[89]\d{10}|471\d{10})", cleaned):
        n = normalize_isbn(m) if m.startswith(("978", "979")) else m
        if n and n not in out:
            out.append(n)
    return out


def clean_ocr_to_search_queries(raw_text: str) -> List[str]:
    """將 OCR 原始多行文字去除價格／出版社口號等雜訊，組出 1～3 組適合書店搜尋的精簡關鍵字。"""
    if not raw_text:
        return []
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in str(raw_text).splitlines()]
    good: List[str] = []
    for ln in lines:
        if len(ln) < 2:
            continue
        stripped = _NOISE_OCR_RE.sub(" ", ln)
        stripped = re.sub(r"[^\w\u4e00-\u9fff\u3040-\u30ff\u3400-\u4dbf\s]+", " ", stripped)
        stripped = re.sub(r"\s+", " ", stripped).strip()
        if len(stripped) >= 2 and not stripped.isdigit():
            if stripped not in good:
                good.append(stripped)
    if not good:
        return []
    queries: List[str] = []
    # 第 1 組：取最長且像書名的前兩行組合
    ranked = sorted(good, key=lambda s: (-min(len(s), 24), good.index(s)))
    q1 = " ".join(ranked[:2]).strip()[:42]
    if q1:
        queries.append(q1)
    if ranked[0] != q1 and len(ranked[0]) >= 3:
        queries.append(ranked[0][:36])
    joined_top = " ".join(good[:3]).strip()[:44]
    if joined_top and joined_top not in queries:
        queries.append(joined_top)
    return queries[:3]


def run_windows_native_ocr(image_path: Path, lang_tag: str = "zh-Hant") -> Dict[str, Any]:
    """
    呼叫 Windows 10/11 原生免費離線 WinRT OCR（Windows.Media.Ocr.OcrEngine）。
    若目前系統非 Windows 或未安裝對應語系套件，安全降級回傳空字串不報錯。
    """
    if os.name != "nt" or not image_path.exists():
        return {"ok": False, "text": "", "engine": "winrt_ocr", "error": "非 Windows 環境或檔案不存在"}

    ps_script = r"""
param([string]$ImgPath, [string]$LangTag)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Media.Ocr, ContentType=WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime]

function Await-Op($WinRtTask, $ResultType) {
    $asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    })[0].MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(10000) | Out-Null
    return $netTask.Result
}

$file = Await-Op ([Windows.Storage.StorageFile]::GetFileFromPathAsync($ImgPath)) ([Windows.Storage.StorageFile])
$stream = Await-Op ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await-Op ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await-Op ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])

$engine = $null
if ($LangTag) {
    try {
        $lang = New-Object Windows.Globalization.Language($LangTag)
        if ([Windows.Media.Ocr.OcrEngine]::IsLanguageSupported($lang)) {
            $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
        }
    } catch {}
}
if (-not $engine) {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
}
if (-not $engine) {
    Write-Output ""
    exit 0
}
$ocrRes = Await-Op ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$lines = @()
foreach ($ln in $ocrRes.Lines) { $lines += $ln.Text }
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Write-Output ($lines -join "`n")
"""
    tmp_ps: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".ps1", encoding="utf-8", delete=False) as tf:
            tf.write(ps_script)
            tmp_ps = Path(tf.name)
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(tmp_ps), str(image_path), lang_tag or "zh-Hant"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=16,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        txt = (proc.stdout or "").strip()
        if proc.returncode == 0 and txt:
            return {"ok": True, "text": txt, "engine": "winrt_ocr", "error": ""}
        return {"ok": False, "text": txt, "engine": "winrt_ocr", "error": (proc.stderr or "").strip()[:180]}
    except Exception as exc:
        return {"ok": False, "text": "", "engine": "winrt_ocr", "error": str(exc)[:180]}
    finally:
        if tmp_ps and tmp_ps.exists():
            try:
                tmp_ps.unlink()
            except OSError:
                pass


def run_gemini_vision_ocr(image_bytes: bytes, api_key: str, mime_type: str = "image/jpeg", timeout: int = 18) -> Dict[str, Any]:
    """
    選配第 3 層：呼叫使用者自填之 Gemini Vision API 解析書籍封面／封底文字，回傳結構化書目 JSON。
    未填寫 api_key 時絕不發出任何外部請求。
    """
    key = str(api_key or "").strip()
    if not key or not image_bytes:
        return {"ok": False, "error": "未設定 Gemini API Key"}
    b64 = base64.b64encode(image_bytes).decode("ascii")
    prompt = (
        "你是一位專精台灣漫畫、輕小說與日本同人誌的圖書辨識助手。"
        "請辨識這張書籍封面或封底照片，只回傳合法 JSON 物件（不要加 Markdown 圍欄），欄位如下："
        '{"title":"完整書名(含集數)","volume_label":"集數純數字或空字串","author":"作者或繪師","publisher":"出版社(同人誌留空)","circle":"同人社團名(商業書留空)","isbn":"13碼ISBN或空字串","search_query":"最適合在網路書店搜尋此書的精簡關鍵字"}'
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={key}"
    payload = {
        "contents": [{
            "parts": [
                {"text": prompt},
                {"inline_data": {"mime_type": mime_type, "data": b64}},
            ]
        }],
        "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
    }
    try:
        resp = requests.post(url, json=payload, timeout=timeout)
        if resp.status_code != 200:
            return {"ok": False, "error": f"Gemini HTTP {resp.status_code}"}
        j = resp.json() or {}
        cands = j.get("candidates") or []
        parts = (((cands[0] or {}).get("content") or {}).get("parts") or []) if cands else []
        raw_txt = str((parts[0] or {}).get("text") or "").strip() if parts else ""
        raw_txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_txt, flags=re.IGNORECASE).strip()
        parsed = json.loads(raw_txt) if raw_txt else {}
        if not isinstance(parsed, dict):
            return {"ok": False, "error": "Gemini 回傳格式非物件"}
        return {
            "ok": True,
            "engine": "gemini_vision",
            "title": str(parsed.get("title") or "").strip(),
            "volume_label": str(parsed.get("volume_label") or "").strip(),
            "author": str(parsed.get("author") or "").strip(),
            "publisher": str(parsed.get("publisher") or "").strip(),
            "circle": str(parsed.get("circle") or "").strip(),
            "isbn": normalize_isbn(str(parsed.get("isbn") or "")),
            "search_query": str(parsed.get("search_query") or parsed.get("title") or "").strip(),
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:180]}


def recognize_book_photo(
    image_path: Path,
    image_bytes: bytes,
    *,
    gemini_api_key: str = "",
    ocr_lang: str = "zh-Hant",
    mime_type: str = "image/jpeg",
) -> Dict[str, Any]:
    """
    執行三層辨識流程，回傳統一結果供後續跨 7 大書庫查書與使用者勾選確認：
      - isbn: 若掃到條碼/ISBN
      - queries: 建議書店搜尋關鍵字陣列（由精準到寬鬆）
      - ocr_text: 原始辨識文字
      - ai_meta: Gemini 結構化欄位（若有啟用）
      - engines_used: 使用的辨識引擎清單
    """
    engines_used: List[str] = []
    ocr_text = ""
    isbns: List[str] = []
    queries: List[str] = []
    ai_meta: Dict[str, Any] = {}

    # 1. 若有設定 Gemini API Key，優先使用多模態視覺精準抽取（對漫畫花體字／同人誌準確率最高）
    if str(gemini_api_key or "").strip():
        gem = run_gemini_vision_ocr(image_bytes, gemini_api_key, mime_type=mime_type)
        if gem.get("ok"):
            engines_used.append("Gemini Vision")
            ai_meta = gem
            if gem.get("isbn"):
                isbns.append(gem["isbn"])
            for q in (gem.get("search_query"), gem.get("title")):
                qs = str(q or "").strip()
                if qs and qs not in queries:
                    queries.append(qs)
            ocr_text = " / ".join(x for x in (gem.get("title"), gem.get("author"), gem.get("publisher") or gem.get("circle")) if x)

    # 2. Windows 10/11 原生免費離線 WinRT OCR（未設 Gemini 或作為補充）
    if not queries:
        win_res = run_windows_native_ocr(image_path, lang_tag=ocr_lang)
        if win_res.get("ok") and win_res.get("text"):
            engines_used.append("Windows 原生 OCR")
            ocr_text = win_res["text"]
            for code in extract_isbn_candidates(ocr_text):
                if code not in isbns:
                    isbns.append(code)
            for q in clean_ocr_to_search_queries(ocr_text):
                if q not in queries:
                    queries.append(q)

    return {
        "ok": bool(isbns or queries or ai_meta),
        "isbn": isbns[0] if isbns else "",
        "isbns": isbns,
        "queries": queries[:4],
        "ocr_text": ocr_text,
        "ai_meta": ai_meta,
        "engines_used": engines_used,
    }
