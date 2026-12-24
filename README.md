# 📚 BookTracker 追書小幫手

![Version](https://img.shields.io/badge/version-v4.1.1-blue?style=flat-square)
![GAS](https://img.shields.io/badge/Google%20Apps%20Script-v4.1.1-16a34a?style=flat-square)
![CI](https://github.com/haruhi9420/BookTracker/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0ea5e9?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-f59e0b?style=flat-square)

專為台灣漫畫與輕小說讀者設計的全方位新書自動追蹤、條碼連刷入庫、閱讀進度與書櫃收納管理、預算與年度回顧分析、以及 Google 試算表雲端藏書管家。

採用 **「Local-First 本機優先 SQLite 主庫 ＋ 無黑窗系統匣常駐 `.exe` ＋ 9 大書源並發可熱修 `scrapers/` 模組 ＋ Google Apps Script v4.0.0（23 欄獨立架構・5 道同步防線・5 分頁行動書庫 App）」** 架構：
- **免安裝瀏覽器外掛**：所有試算表讀寫、單次批次寫入、雲端規則備份與手機離線查書皆透過個人 Google Apps Script 橋接完成。
- **外部模組可熱修**：未來任一書店網站改版時，只需修改 `scrapers/` 內對應的 `.py` 檔案並於網頁點「重新載入」，完全不用重新打包 `.exe`。
- **偏好集中於主程式目錄 ＋ 雲端規則備份**：條碼模式、系列分流、關注／黑名單等規則集中記憶於 `config.json`（不依賴瀏覽器），並支援 **一鍵匯出不含密鑰的純規則 JSON** 或 **備份至試算表隱藏分頁 `_BookTracker設定備份`** 輕鬆換機！

> 📖 **完整圖文指南**：[docs/使用說明書.md](docs/使用說明書.md) ｜ **Google 試算表部署教學**：[gas/SETUP.md](gas/SETUP.md)

![BookTracker v3.0.0 每日新書勾選主介面](docs/images/tab1_newbooks.png)

---

## ✨ 核心功能亮點（v4.1.1・單本四合一自訂關鍵字搜圖＆改連結/ISBN自動刷新・同人社團＆擴充套件・全站中文 IME 極速優化）

| 模組 | 特色說明 |
| :--- | :--- |
| **🎨 同人社團 ↔ 作者管理 ＋ 🧩 Chrome / Edge 伴侶擴充套件（v4.1.0）** | 新增獨立 `🎨 同人社團／作者` 分頁管理社團與筆名對應、統計已購／待購／商店已知作品與入手率；隨附 `browser_extension/` Manifest V3 本機擴充套件，支援 **Melonbooks（哈密瓜）** 與 **Toranoana（虎之穴，含 R18 站點）** 商品頁／社團頁即時提示「✅ 已購／🛒 待購／✍️ 簽名本模式（該社團或作者買過任一本即高亮提示）」、**通常注文履歴一鍵匯入已購**與可選 **低頻閒置背景慢爬**！ |
| **🖼️ 藏書書架牆純淨封面 ＋ 單本四合一封面修正（自訂關鍵字／改連結與 ISBN 自動刷新）（v4.1.1）** | 書架牆（電腦端＋手機端）在封面圖片載入後**自動隱藏中央備用書名**；單本「✏️ 編輯」視窗內建 **四合一封面修正器**（直接貼圖片／商品頁網址、**獨立「自訂搜圖關鍵字」輸入框＋「商品連結置頂 → 純 ISBN 精準搜 → 書名補搜」三層線上搜圖**、本機上傳 JPG・PNG・WebP）；當您更新「商品連結」或「ISBN」並儲存時，系統會**自動解除滴灌冷卻、即時重抓或遷移本機永久 WebP 並同步刷新書架牆**！ |
| **⚡ 全站中文 IME 組字保護 ＋ 惰性分頁渲染 ＋ 0ms Ctrl+K ＋ 整理精靈排除（v4.1.0）** | 全站所有搜尋框導入 `compositionstart/compositionend` 中文輸入法組字保護與 180ms 防抖（打注音選字完才搜、不再跳空卡頓），搭配分頁惰性渲染、預建搜尋索引、分批「載入更多」與 **0ms 前端本地直搜 `Ctrl+K`**；頂部導覽列統一收斂 `🔄 同步試算表` 鈕並精簡標題列；**書名一致化整理精靈**新增每組「✅ 標記已整理（不再顯示）」與回溯還原；還原中心同步整合「☁️ 試算表雲端回滾庫」頁籤與完整 23 欄 Excel 匯出！ |
| **📐 完整 23 欄獨立化（A–W）＋ ⚡ Local-First 5 道同步防線 ＋ 🔒 保護鎖（v4.0.0）** | `備註` 欄（M 欄）100% 歸還純個人筆記！`載體類型`、`閱讀進度`、`個人評分`、`書櫃位置`、`書況`、`借閱狀態`、`社團`、`ISBN`、`辨識鍵`、`系統ID` 全面獨立欄位；電腦端編輯／借還 `<50ms` 秒寫本機並防抖批次推雲端，搭配 3 張隱藏保護系統分頁、雙邊 **🔒 分頁保護鎖**、異常消失列補回與全站 0 筆防洗白！ |
| **📱 全功能 5 分頁行動 App ＋ 📆 單本／縮小範圍 iOS & Android 行事曆（v4.0.0）** | 手機頁（`?page=mobile`）底部 5 分頁：**`🖼️ 書架`**（套書／單冊、`IndexedDB` 可選封面快取、點擊編輯 23 欄與借還退回）、**`🔍 查書`**（0 消耗掃碼／模糊查詢＋7 大書庫）、**`🛒 待購`**（購物籃＋**`🆕 同步新書`**）、**`📅 月曆`**（自動偵測 iOS Apple `.ics`／Android Google 行事曆＋**`🔍 斷集偵測`**）、**`⚙️ 統計`**！ |

---

## 🖼️ 介面預覽（100% 去識別化示範畫面）

### 電腦端：新書跨店比價、閱讀書櫃久借管理、預算年度回顧與自動分頁設定

| 🔫 條碼三模式防誤刷與「↩️ 誤刷復原」 | ✍️ 會場手動錄入與 6 源完整度比對 |
| :---: | :---: |
| ![表單管理與條碼入庫](docs/images/tab2_sheet.png) | ![會場手動錄入與比對視窗](docs/images/tab2_verify_modal.png) |

| 🛒 待購買清單（已發售分流・批次互轉・編輯・比價） | ✏️ 單筆即時編輯（含閱讀・評分・書櫃・書況） |
| :---: | :---: |
| ![電子書待購買清單](docs/images/tab_wishlist_ebook.png) | ![單筆書籍即時編輯視窗](docs/images/tab_edit_modal.png) |

| 📚 已購買清單（閱讀・評分・書櫃・30天久借・批次操作） | 📈 預算警戒・積書率・年度藏書回顧・斷集補登 |
| :---: | :---: |
| ![獨立已購買清單](docs/images/tab3_purchased.png) | ![統計斷集月曆](docs/images/tab6_stats.png) |

| 📋 即時動作流程 LOG 檢視器 | ⚙️ 系統設定（自動偵測分頁・預算上限・雲端規則備份） |
| :---: | :---: |
| ![執行紀錄 LOG](docs/images/tab5_logs.png) | ![系統設定](docs/images/tab4_settings.png) |

### 手機端：3 分頁零消耗純本機快查、已購買總表、免等連網會場錄入與待購購物籃（`?page=mobile`）

| ⚡ 0 消耗條碼／模糊查書 | 📚 新增「已購買清單」總表 | 🟢 查無紀錄自由選（免強連網） | 🛒 待購購物籃試算 |
| :---: | :---: | :---: | :---: |
| ![手機端命中待購](docs/images/mobile_1_wishlist.png) | ![手機端已購買總表](docs/images/mobile_2_purchased.png) | ![手機端查無紀錄自由選擇](docs/images/mobile_3_online_verify.png) | ![手機端待購購物籃](docs/images/mobile_4_basket.png) |

---

## 🚀 快速開始

### 方式一：一般使用者（免安裝 Python，下載打包版）
1. 前往本專案右側 **[Releases](../../releases)** 下載最新版的 `BookTracker_v4.1.1_Windows.zip` 並解壓縮。
2. 依 [gas/SETUP.md](gas/SETUP.md) 將 `gas/Code.gs`（v4.1.1，已安裝 v4.1.0 者免重部署可完全相容）貼入 Google 試算表「擴充功能 → Apps Script」部署為網頁應用程式，取得 `/exec` 網址。
3. 雙擊 `BookTracker.exe`（自動開啟 `http://127.0.0.1:8765` 並常駐右下角系統匣），於 **⚙️ 外附模組與系統設定** 貼上 `/exec` 網址儲存並測試連線即可開始使用！
4. （選用同人功能）在 Chrome（`chrome://extensions/`）或 Edge（`edge://extensions/`）開啟「開發人員模式」→「載入未封裝項目」，選擇 `browser_extension/` 資料夾即可啟用哈密瓜／虎之穴伴侶擴充套件！

### 方式二：開發者（從原始碼執行與打包）
```bash
# 1. 建立虛擬環境並安裝相依套件
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# 2. 啟動本機網頁伺服器
python app.py

# 3. 執行完整自動化測試（56 項）
pytest -c pytest.ini tests -q

# 4. 打包獨立 Windows 執行檔（產出至 dist/BookTracker/）
python build_exe.py
```

---

## 📁 專案結構

```text
BookTracker/
├── app.py                   # Flask / Waitress 本機伺服器（APP_VERSION v4.1.1、Local-First、三層封面搜圖與自動刷新、同人 API、每日滴灌與 .ics）
├── build_exe.py             # PyInstaller 打包腳本（--onedir --noconsole，一併打包 scrapers/、gas/、browser_extension/）
├── core/                    # 核心引擎（doujin 同人社團引擎、sync_engine 本地優先、cover_vault 永久 WebP 與商品頁抓圖、calendar_ics、23 欄解析、去重、統計、排程）
├── browser_extension/       # ★ Chrome / Edge Manifest V3 同人追書伴侶（Melonbooks 哈密瓜 & Toranoana 虎之穴，含 R18／簽名本提醒／注文履歴匯入／閒置慢爬）
├── scrapers/                # ★ 9 大外部可熱修爬蟲模組（誠品、金石堂、博客來、東立、角川、青文、尖端、長鴻、台灣東販官網）
├── web/                     # 單頁式前端網頁介面（index.html・IME 極速優化、藏書書架牆、同人社團分頁、單本封面修正、雲端回滾庫）
├── gas/
│   ├── Code.gs              # Google Apps Script v4.1.1（23 欄自動遷移＋3 張隱藏保護系統分頁＋分頁保護鎖＋op_id 冪等批次同步＋.ics 端點＋5 分頁行動 App）
│   └── SETUP.md             # Apps Script v4.1.1 部署、升級與行動 5 分頁 App 教學
├── docs/
│   ├── 使用說明書.md          # 完整圖文操作指南（v4.1.1）
│   └── images/              # 100% 去識別化功能截圖
├── tests/                   # 自動化單元與整合測試套件（56 項）
├── requirements.txt         # Python 相依套件清單
└── LICENSE                  # MIT License
```

> 🔒 **隱私安全保護**：個人設定 `config.json`、本機資料庫 `data/`、紀錄檔 `logs/` 與匯出檔 `exports/` 皆已寫入 `.gitignore`，絕不會納入版本控制。
