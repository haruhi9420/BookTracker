"""
打包腳本：使用 PyInstaller (--onedir) 產出免裝 Python 即可執行的 BookTracker.exe，
並將可隨時修改的外部 scrapers/、gas/、README.md 與每日排程範例複製到輸出目錄旁。
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST_DIR = ROOT / "dist" / "BookTracker"


def build() -> None:
    # 若已有使用者設定檔與資料夾，打包前先暫存備份避免被覆蓋（若上次中斷則保留既有備份）
    backup_dir = ROOT / "build" / "_user_preserve"
    backup_dir.mkdir(parents=True, exist_ok=True)
    preserve_names = ("config.json", "config.json.bak", "config.legacy.json", "data", "logs", "BookTracker_使用說明書.pdf", "使用說明書.md", "docs_images")
    for item_name in preserve_names:
        p = DIST_DIR / item_name
        if p.exists():
            dst = backup_dir / item_name
            if dst.exists():
                if dst.is_dir():
                    shutil.rmtree(dst)
                else:
                    dst.unlink()
            if p.is_dir():
                shutil.copytree(p, dst)
            else:
                shutil.copy2(p, dst)
    preserved = [n for n in preserve_names if (backup_dir / n).exists()]

    stage_dist = ROOT / "build" / "_dist_stage"
    if stage_dist.exists():
        shutil.rmtree(stage_dist)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--noconsole",
        "--distpath",
        str(stage_dist),
        "--name",
        "BookTracker",
        "--add-data",
        f"{ROOT / 'web'};web",
        "--add-data",
        f"{ROOT / 'gas'};gas",
        # 預先打包常用爬蟲與解析套件，方便未來修改外部 scrapers/*.py 時免重包 .exe
        "--hidden-import",
        "requests",
        "--hidden-import",
        "urllib3",
        "--hidden-import",
        "certifi",
        "--hidden-import",
        "charset_normalizer",
        "--hidden-import",
        "bs4",
        "--hidden-import",
        "soupsieve",
        "--hidden-import",
        "lxml",
        "--hidden-import",
        "lxml.etree",
        "--hidden-import",
        "lxml.html",
        "--hidden-import",
        "html.parser",
        "--hidden-import",
        "xml.etree.ElementTree",
        "--hidden-import",
        "openpyxl",
        "--hidden-import",
        "serial",
        "--hidden-import",
        "serial.tools.list_ports",
        "--hidden-import",
        "waitress",
        "--hidden-import",
        "pystray",
        "--hidden-import",
        "PIL",
        "--hidden-import",
        "PIL.Image",
        "--hidden-import",
        "PIL.ImageDraw",
        str(ROOT / "app.py"),
    ]
    print("Running PyInstaller:", " ".join(cmd))
    subprocess.run(cmd, cwd=str(ROOT), check=True)

    # 將建置成果同步至 dist/BookTracker（不刪除 dist/BookTracker 本身，避免檔案總管開啟該目錄時報 WinError 32）
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    for child in list(DIST_DIR.iterdir()):
        if child.name in preserve_names:
            continue
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()
    staged_app = stage_dist / "BookTracker"
    for item in staged_app.iterdir():
        dst = DIST_DIR / item.name
        if dst.exists():
            if dst.is_dir():
                shutil.rmtree(dst)
            else:
                dst.unlink()
        if item.is_dir():
            shutil.copytree(item, dst)
        else:
            shutil.copy2(item, dst)
    shutil.rmtree(stage_dist, ignore_errors=True)

    # 複製外部可編輯的 scrapers/、gas/ 與 browser_extension/ 到 BookTracker.exe 同層目錄
    for folder_name in ("scrapers", "gas", "browser_extension"):
        src = ROOT / folder_name
        if not src.exists():
            continue
        dst = DIST_DIR / folder_name
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))

    # 複製最新使用說明（README、Markdown 說明書與 PDF 說明書；若 PDF 正被開啟鎖定則溫和略過）
    readme = ROOT / "README.md"
    if readme.exists():
        shutil.copy2(readme, DIST_DIR / "README.md")
    for doc_src, doc_dst in (
        (ROOT / "docs" / "使用說明書.md", DIST_DIR / "使用說明書.md"),
        (ROOT / "docs" / "BookTracker_使用說明書.pdf", DIST_DIR / "BookTracker_使用說明書.pdf"),
    ):
        if doc_src.exists():
            try:
                shutil.copy2(doc_src, doc_dst)
            except PermissionError:
                pass

    # 產生每日排程批次檔（方便直接掛到 Windows 工作排程器）
    bat = DIST_DIR / "每日排程抓取新書.bat"
    bat.write_text(
        "@echo off\r\ncd /d \"%~dp0\"\r\nBookTracker.exe --fetch-only\r\n",
        encoding="utf-8",
    )

    # 還原先前備份的使用者 config.json、data/ 與說明書（若原本就已保留於原地則免覆蓋，避免使用者正開著 PDF 報 WinError 32）
    for item_name in preserved:
        src = backup_dir / item_name
        dst = DIST_DIR / item_name
        if dst.exists():
            continue
        if src.is_dir():
            shutil.copytree(src, dst)
        else:
            shutil.copy2(src, dst)
    if backup_dir.exists():
        shutil.rmtree(backup_dir, ignore_errors=True)

    print("\nBuild succeeded!")
    print(f"Output folder: {DIST_DIR}")
    print(f"Executable:    {DIST_DIR / 'BookTracker.exe'}")
    print(f"Scrapers dir:  {DIST_DIR / 'scrapers'}")


if __name__ == "__main__":
    build()
