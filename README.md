# 📚 BookTracker 追書小幫手

![Version](https://img.shields.io/badge/version-v2.7.0-blue?style=flat-square)
![GAS](https://img.shields.io/badge/Google%20Apps%20Script-v2.7.0-16a34a?style=flat-square)
![CI](https://github.com/haruhi9420/BookTracker/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0ea5e9?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-f59e0b?style=flat-square)

專為台灣漫畫與輕小說讀者設計的新書自動追蹤、條碼連刷防誤刷、會場手動錄入與 Google 試算表藏書管理工具。

採用 **「無黑窗系統匣常駐 `.exe` ＋ 外部可熱修 `scrapers/` 模組 ＋ Google Apps Script v2.7.0 雲端橋接（含手機現場掃碼查書、會場錄入與待購購物籃總表）」** 架構：
- **免安裝瀏覽器外掛**：所有試算表讀寫與手機查書皆透過個人 Google Apps Script 橋接完成。
- **外部模組可熱修**：未來任一書店網站改版時，只需修改 `scrapers/` 內對應的 `.py` 檔案並於網頁點「重新載入」，完全不用重新打包 `.exe`。
- **偏好集中於主程式目錄**：條碼掃描模式與介面篩選偏好全數記憶於 `config.json`，不依賴瀏覽器 `localStorage`。

> 📖 **完整圖文指南**：[docs/使用說明書.md](docs/使用說明書.md) ｜ **Google 試算表部署教學**：[gas/SETUP.md](gas/SETUP.md)

![BookTracker 每日新書勾選主介面](docs/images/tab1_newbooks.png)

---

## ✨ 核心功能亮點（v2.7.0）

| 模組 | 特色說明 |
| :--- | :--- |
| **🆕 每日新書勾選** | 支援 **誠品線上**、**金石堂**、**博客來（Discord 唯讀 Bot / HTML / CSV）** 以及 **東立官網（預定出書表＋新刊）**、**台灣角川官網（預購／特裝限定版）**；內建 **👑 特別關注鎏金置頂**、**🚫 一鍵黑名單**、多選出版社、4 層補圖與 **防重複購買 2 次確認**。 |
| **🛡️ 條碼三模式防誤刷＋一鍵復原** | 支援 **Cino FuzzyScan USB-COM 背景連刷**與 **HID 掃描槍**；提供 **`🟡 手動確認（預設）`**／**`🟢 自動入庫`**／**`🧪 測試純查詢（100% 唯讀）`** 三模式並記憶於主程式 `config.json`（不依賴瀏覽器）；支援掃碼卡片 **`↩️ 誤刷復原`**、已購列 **`↩️ 退回待購` / `🗑️ 刪除`** 與待購列 **`🗑️ 移除`**。 |
| **🛒 獨立待購 ＋ 📚 獨立已購（編輯・電子書城・借出）** | 兩大清單並列於頂部導覽列，開啟即秒讀本機快取；每列支援 **`✏️ 單筆即時編輯`**、待購 **`⇄ 實體／電子互轉`**、電子書直達 **📘 BookWalker / 📗 Kobo / 📙 Readmoo** 一鍵比價搜尋，以及已購 **`🤝 借出／歸還`** 追蹤與獨立篩選！ |
| **✍️ 會場手動錄入 ＋ 📊 6 源模糊比對** | 針對漫博、動漫節、國際書展、FF、CWT、哈密瓜書店、虎之穴、買動漫等會場限定版／同人誌／日文原版書，支援跳字模糊搜尋與 6 源並行比對（誠品・金石堂・博客來快取・Google Books・openBD 日本・我的書單同系列 +1），附防蓋寫保護與連續錄入。 |
| **📱 手機現場掃碼 ＋ 🛍️ 待購總表購物籃（GAS v2.7）** | 手機網頁（`?page=mobile`）內建 **ZXing-C++ WASM** 雙按鈕條碼辨識（**100% 純查詢不自動寫入**），並新增 **`🛒 我的待購總表`** 分頁，出門邊逛邊勾選即時試算購物籃總金額、結帳一鍵批次轉已購！ |
| **📈 統計・⏰ 發售倒數獨立推播・🔍 斷集點擊補登** | 待購預算與消費統計、**未來 14 天發售倒數清單＋獨立 Discord Webhook 提醒（不與抓書混用）**、**斷集偵測點擊缺集直接搜全書店一鍵補登至「已購買」或「待購」**、發售月曆、Excel 備份與去識別化分享 `.zip`。 |
| **⏰ 系統匣常駐・方案 A/B/C・🔄 GitHub 版本檢查** | 啟動自動刷新、內建定時器、Windows 排程三合一，搭配全動作 `logs/` 紀錄、設定頁一鍵檢查 GitHub 新版本與 GitHub Actions 自動化 CI 測試。 |

---

## 🖼️ 介面預覽（100% 去識別化示範畫面）

### 電腦端：條碼三模式防誤刷、獨立待購／已購清單與會場多書店比對

| 🔫 條碼三模式切換與「↩️ 誤刷復原」 | ✍️ 會場手動錄入與 6 源完整度比對 |
| :---: | :---: |
| ![表單管理與條碼入庫](docs/images/tab2_sheet.png) | ![會場手動錄入與比對視窗](docs/images/tab2_verify_modal.png) |

| 🛒 電子書待購（BW／Kobo／Readmoo 比價・互轉・編輯） | ✏️ 單筆書籍即時編輯視窗（全欄同步試算表） |
| :---: | :---: |
| ![電子書待購買清單](docs/images/tab_wishlist_ebook.png) | ![單筆書籍即時編輯視窗](docs/images/tab_edit_modal.png) |

| 📚 獨立「已購買清單」（🤝 出借／歸還・退回待購） | 📈 消費統計・⏰ 發售倒數・🔍 斷集點擊補登 |
| :---: | :---: |
| ![獨立已購買清單](docs/images/tab3_purchased.png) | ![統計斷集月曆](docs/images/tab6_stats.png) |

| 📋 即時動作流程 LOG 檢視器 | ⚙️ 系統設定（5 大書源・獨立發售 Webhook・版本檢查） |
| :---: | :---: |
| ![執行紀錄 LOG](docs/images/tab5_logs.png) | ![系統設定](docs/images/tab4_settings.png) |

### 手機端：書店現場掃碼查書、會場錄入與「🛒 待購總表購物籃」（`?page=mobile`）

| 🟡 命中待購買清單 | 🔴 命中已購買警告 | 🔵 清單外反查／會場錄入 | 🛒 待購總表購物籃試算 |
| :---: | :---: | :---: | :---: |
| ![手機端命中待購](docs/images/mobile_1_wishlist.png) | ![手機端防誤買警告](docs/images/mobile_2_purchased.png) | ![手機端清單外反查核對](docs/images/mobile_3_online_verify.png) | ![手機端待購購物籃](docs/images/mobile_4_basket.png) |

---

## 🚀 快速開始

### 方式一：一般使用者（免安裝 Python，下載打包版）
1. 前往本專案右側 **[Releases](../../releases)** 下載最新版的 `BookTracker_v2.7.0_Windows.zip` 並解壓縮。
2. 依 [gas/SETUP.md](gas/SETUP.md) 將 `gas/Code.gs` 貼入 Google 試算表「擴充功能 → Apps Script」部署為網頁應用程式，取得 `/exec` 網址。
3. 雙擊 `BookTracker.exe`（自動開啟 `http://127.0.0.1:8765` 並常駐右下角系統匣），於 **⚙️ 外附模組與系統設定** 貼上 `/exec` 網址儲存並測試連線即可開始使用！

### 方式二：開發者（從原始碼執行與打包）
```bash
# 1. 建立虛擬環境並安裝相依套件
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# 2. 啟動本機網頁伺服器
python app.py

# 3. 執行完整單元測試
pytest -c pytest.ini tests -q

# 4. 打包獨立 Windows 執行檔（產出至 dist/BookTracker/）
python build_exe.py
```

---

## 📁 專案結構

```text
BookTracker/
├── app.py                   # Flask / Waitress 本機伺服器與系統匣入口
├── build_exe.py             # PyInstaller 打包腳本（--onedir --noconsole）
├── core/                    # 核心引擎（書名正規化、去重、補圖、統計斷集、條碼槍、排程、LOG）
├── scrapers/                # ★ 外部可熱修書店爬蟲模組（誠品、金石堂、博客來、東立官網、台灣角川官網）
├── web/                     # 單頁式前端網頁介面（index.html）
├── gas/
│   ├── Code.gs              # Google Apps Script v2.7.0（試算表橋接＋手機掃碼查書與待購購物籃）
│   └── SETUP.md             # Apps Script 部署、升級與手機現場查書教學
├── docs/
│   ├── 使用說明書.md          # 完整圖文操作指南
│   └── images/              # 100% 去識別化功能截圖
├── tests/                   # 自動化單元測試套件
├── requirements.txt         # Python 相依套件清單
└── LICENSE                  # MIT License
```

> 🔒 **隱私安全保護**：個人設定 `config.json`、本機資料庫 `data/`、紀錄檔 `logs/` 與匯出檔 `exports/` 皆已寫入 `.gitignore`，絕不會納入版本控制。
