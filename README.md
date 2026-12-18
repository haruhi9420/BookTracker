# 📚 BookTracker 追書小幫手

![Version](https://img.shields.io/badge/version-v2.9.0-blue?style=flat-square)
![GAS](https://img.shields.io/badge/Google%20Apps%20Script-v2.9.0-16a34a?style=flat-square)
![CI](https://github.com/haruhi9420/BookTracker/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0ea5e9?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-f59e0b?style=flat-square)

專為台灣漫畫與輕小說讀者設計的新書自動追蹤、條碼連刷防誤刷、會場手動錄入與 Google 試算表藏書管理工具。

採用 **「無黑窗系統匣常駐 `.exe` ＋ 9 大外部可熱修 `scrapers/` 模組 ＋ Google Apps Script v2.9.0 雲端橋接（含系列專屬分流釘選＋舊書習慣自動繼承、已發售／未發售分流、全欄位升降冪排序、雙向出版社分流、統合書店官方分類黑名單、手機掃碼與待購購物籃）」** 架構：
- **免安裝瀏覽器外掛**：所有試算表讀寫與手機查書皆透過個人 Google Apps Script 橋接完成。
- **外部模組可熱修**：未來任一書店網站改版時，只需修改 `scrapers/` 內對應的 `.py` 檔案並於網頁點「重新載入」，完全不用重新打包 `.exe`。
- **偏好集中於主程式目錄**：條碼掃描模式與介面篩選偏好全數記憶於 `config.json`，不依賴瀏覽器 `localStorage`。

> 📖 **完整圖文指南**：[docs/使用說明書.md](docs/使用說明書.md) ｜ **Google 試算表部署教學**：[gas/SETUP.md](gas/SETUP.md)

![BookTracker 每日新書勾選主介面](docs/images/tab1_newbooks.png)

---

## ✨ 核心功能亮點（v2.9.0）

| 模組 | 特色說明 |
| :--- | :--- |
| **🆕 9 大書源搶先追新書 ＋ 🏷️ 官方分類排除** | 支援 **誠品・金石堂・博客來（Discord 唯讀 Bot）・東立官網・台灣角川官網・青文官網・尖端官網・長鴻官網・台灣東販官網** 9 大書源搶先刷新未來新書；內建 **👑 特別關注**、**🚫 統合書店官方分類黑名單（BL／GL／女性向／18禁／題材／產地等，絕不誤殺）**與 4 層補圖。 |
| **📌 系列專屬分流釘選 ＋ 🔁 舊書習慣自動繼承** | **三層優先權分流（方案 B）**：支援單書改實體／電子書時一鍵 **「📌 記住此系列以後續集接續」**（新書卡片 `⇄`、待購清單互轉、`⭐ 追蹤系列` 分頁、設定頁 4 處連動），並可自動繼承試算表既有的單一版本購買習慣（標示 `🔁`，混買不亂猜），搭配 **📦/📱 雙向出版社分流** 與 **⭐ 自訂常用出版社**！ |
| **🛡️ 條碼三模式防誤刷＋一鍵復原** | 支援 **Cino FuzzyScan USB-COM 背景連刷**與 **HID 掃描槍**；提供 **`🟡 手動確認（預設）`**／**`🟢 自動入庫`**／**`🧪 測試純查詢（100% 唯讀）`** 三模式並記憶於主程式 `config.json`（不依賴瀏覽器）；支援掃碼卡片 **`↩️ 誤刷復原`**、已購列 **`↩️ 退回待購` / `🗑️ 刪除`** 與待購列 **`🗑️ 移除`**。 |
| **🛒 待購（已發售分流・排序・編輯）＋ 📚 已購（借出追蹤）** | 待購買清單**預設只顯示 `✅ 已發售可購買`** 防誤認未上市書（點 `📋 全部` 採上下分區＋未發售半透明徽章與轉已購防呆）；兩大清單皆支援**全欄位升冪 ▲／降冪 ▼ 排序**、**`✏️ 單筆編輯`**、**`⇄ 實體⇄電子互轉`**、電子書直達 **BW／Kobo／Readmoo** 與已購 **`🤝 借出／歸還`** 管理！ |
| **✍️ 會場手動錄入 ＋ 📊 6 源模糊比對** | 針對漫博、動漫節、國際書展、FF、CWT、哈密瓜書店、虎之穴、買動漫等會場限定版／同人誌／日文原版書，支援跳字模糊搜尋與 6 源並行比對（誠品・金石堂・博客來快取・Google Books・openBD 日本・我的書單同系列 +1），附防蓋寫保護與連續錄入。 |
| **📱 手機掃碼 ＋ 🛍️ 待購購物籃（GAS v2.8）** | 手機網頁（`?page=mobile`）內建 **ZXing-C++ WASM** 掃碼（100% 純查詢不自動寫入），第 2 分頁 **`🛒 我的待購總表`** 預設僅顯示 **`✅ 已發售可買`**（點全部上下分區），邊逛邊勾即時試算 NT$ 總額並附未發售防呆！ |
| **📈 預算拆解・⏰ 發售獨立推播・📅 4 色月曆・🔍 斷集補登** | 預算自動拆解「已發售 vs 未發售預購」、**獨立發售倒數 Discord Webhook（不與抓書混用）**、**4 色發售月曆（自動合併待購清單＋🎯 只看我的書開關）**、斷集點擊缺集一鍵補登已購或待購、Excel 備份與去識別化分享 `.zip`。 |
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

| 📋 即時動作流程 LOG 檢視器 | ⚙️ 系統設定（9 大書源・系列分流釘選・官方分類黑名單・版本檢查） |
| :---: | :---: |
| ![執行紀錄 LOG](docs/images/tab5_logs.png) | ![系統設定](docs/images/tab4_settings.png) |

### 手機端：書店現場掃碼查書、會場錄入與「🛒 待購總表購物籃」（`?page=mobile`）

| 🟡 命中待購買清單 | 🔴 命中已購買警告 | 🔵 清單外反查／會場錄入 | 🛒 待購總表購物籃試算 |
| :---: | :---: | :---: | :---: |
| ![手機端命中待購](docs/images/mobile_1_wishlist.png) | ![手機端防誤買警告](docs/images/mobile_2_purchased.png) | ![手機端清單外反查核對](docs/images/mobile_3_online_verify.png) | ![手機端待購購物籃](docs/images/mobile_4_basket.png) |

---

## 🚀 快速開始

### 方式一：一般使用者（免安裝 Python，下載打包版）
1. 前往本專案右側 **[Releases](../../releases)** 下載最新版的 `BookTracker_v2.9.0_Windows.zip` 並解壓縮。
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
├── scrapers/                # ★ 9 大外部可熱修爬蟲模組（誠品、金石堂、博客來、東立、角川、青文、尖端、長鴻、台灣東販官網）
├── web/                     # 單頁式前端網頁介面（index.html）
├── gas/
│   ├── Code.gs              # Google Apps Script v2.8.0（試算表橋接＋雙向分流＋手機掃碼與已發售待購購物籃）
│   └── SETUP.md             # Apps Script 部署、升級與手機現場查書教學
├── docs/
│   ├── 使用說明書.md          # 完整圖文操作指南
│   └── images/              # 100% 去識別化功能截圖
├── tests/                   # 自動化單元測試套件
├── requirements.txt         # Python 相依套件清單
└── LICENSE                  # MIT License
```

> 🔒 **隱私安全保護**：個人設定 `config.json`、本機資料庫 `data/`、紀錄檔 `logs/` 與匯出檔 `exports/` 皆已寫入 `.gitignore`，絕不會納入版本控制。
