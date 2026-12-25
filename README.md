# 📚 BookTracker 追書小幫手

![Version](https://img.shields.io/badge/version-v4.7.0-blue?style=flat-square)
![GAS](https://img.shields.io/badge/Google%20Apps%20Script-v4.7.0-16a34a?style=flat-square)
![Extension](https://img.shields.io/badge/Browser%20Extension-v4.5.0-f59e0b?style=flat-square)
![CI](https://github.com/haruhi9420/BookTracker/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0ea5e9?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-8b5cf6?style=flat-square)

專為漫畫、輕小說與同人誌收藏者打造的 **全方位追書與個人藏書管家**。  
所有資料完全儲存在**你自己的 Google 試算表**與**本機 SQLite**（Local-First 本地優先），免月費、免架伺服器、不經第三方雲端，支援 **Windows 桌面版（4 大商業級視覺主題 × 深淺雙色 × 側欄／網格自由混搭）**、**Chrome / Edge 伴侶擴充套件** 與 **免安裝手機 5 分頁行動 App**。

> 📖 **完整圖文使用說明書**：[docs/使用說明書.md](docs/使用說明書.md) ｜ **Google Apps Script 部署教學**：[gas/SETUP.md](gas/SETUP.md) ｜ **瀏覽器伴侶擴充套件指南**：[browser_extension/README.md](browser_extension/README.md)

![BookTracker v4.5.0 每日新書勾選主介面](docs/images/tab1_newbooks.png)

---

## 💡 為什麼使用 BookTracker？

- **不錯過任何新刊與特裝版**：每日並發彙整台灣 9 大通路新書（含 BOOK☆WALKER 電子新書比對），已追系列自動高亮置頂，大字日曆卡片搭配發售倒數與 Discord 獨立提醒。
- **逛書店不再買重複**：手機瀏覽器開啟專屬頁面（`?page=mobile`）即可 0 消耗離線掃碼／跳字查書，立刻告訴你「這集買過了沒、放在哪一格書櫃、還缺哪幾集」。
- **視覺化藏書書架牆**：永久本機 WebP 封面圖庫，支援 **套書卡片 ⇄ 單冊展開 ⇄ 實體書櫃地圖** 三視角與 **輕小說／漫畫／同人本** 四大分區，並提供 `🙈 安全模式` 模糊保護。
- **同人誌與電子書一站管理**：內建本機瀏覽器擴充套件（僅連 `127.0.0.1`、不存帳密），支援 **Melonbooks（哈密瓜）**、**Toranoana（虎之穴）** 與 **BOOK☆WALKER（台灣／日本）** 訂單匯入、簽名本收藏徽章與 `實體+電子` 雙版本管理。
- **台幣／日圓雙幣消費與預算管理**：自動區分 `NT$` 與 `¥` 統計、導入台灣銀行即時日圓匯率換算，並支援斷集偵測補登與 Apple / Google 行事曆（`.ics`）匯出。

---

## 🚀 5 分鐘快速開始（全新使用者）

### 步驟 1：下載並解壓縮程式
前往右側 **[Releases](../../releases)** 下載最新版 `BookTracker_v4.7.0_Windows.zip`，解壓縮至任一資料夾（例如 `D:\BookTracker\`），免安裝 Python。

### 步驟 2：建立空白 Google 試算表並部署 Apps Script（一次設定）
1. 在你的 Google 雲端硬碟新建一份 **全新空白 Google 試算表**（免手動建立任何分頁，系統會自動建立標準 24 欄工作表）。
2. 點選上方選單 **擴充功能（Extensions）→ Apps Script**，將資料夾內 `gas/Code.gs`（`v4.7.0`）全部貼上並按 `Ctrl + S` 儲存。
3. 點右上角 **部署（Deploy）→ 新增部署作業（New deployment）** → 類型選 **網頁應用程式（Web app）**：
   - 執行身分（Execute as）：**我（Me）**
   - 誰可以存取（Who has access）：**所有人（Anyone）**
4. 完成授權後，複製結尾為 `/exec` 的 **網頁應用程式網址**（詳細圖文步驟見 [gas/SETUP.md](gas/SETUP.md)）。

### 步驟 3：啟動 `BookTracker.exe` 並貼上網址
1. 雙擊 `BookTracker.exe`，程式會自動開啟瀏覽器 `http://127.0.0.1:8765` 並常駐 Windows 右下角系統匣。
2. 切換至 **⚙️ 外附模組與系統設定**，貼上步驟 2 的 `/exec` 網址 → 按 **「💾 儲存全部設定」** → 按 **「🔌 測試 Google 試算表連線」** 即完成啟用！
3. 回到 **🆕 每日新書勾選** 按 **「🔄 立即抓取最新新書」**，勾選想買的書送出即可開始使用（系統會自動在你的試算表建立標準 24 欄分頁）。

### 步驟 4（選用）：啟用手機 App 與瀏覽器伴侶套件
- **📱 手機行動 App**：在「📊 表單管理與條碼入庫」點 **「📱 複製手機現場查書網址」**，用手機 Safari / Chrome 開啟並「加入主畫面」即可像原生 App 使用。
- **🧩 瀏覽器伴侶套件**：在 Chrome（`chrome://extensions/`）或 Edge（`edge://extensions/`）開啟「開發人員模式（Developer mode）」→「載入未封裝項目（Load unpacked）」選擇 `browser_extension/` 資料夾，即可連動哈密瓜／虎之穴／BOOK☆WALKER。

---

## 🏗️ 系統運作架構

```mermaid
flowchart LR
    subgraph Sources["📚 9 大書源・條碼槍・瀏覽器伴侶套件"]
        S1["誠品・金石堂・東立(含小說行事曆)<br/>角川・青文・尖端・長鴻・台灣東販<br/>(5 執行緒並發・可熱修 scrapers/)"]
        S2["Discord 唯讀 Bot（選配）<br/>(博客來新書速報 Embed)"]
        S3["USB-COM / HID 條碼槍<br/>＋ Chrome / Edge 伴侶套件<br/>(哈密瓜・虎之穴・BOOK☆WALKER)"]
    end

    subgraph Core["⚡ BookTracker.exe（Local-First・4 大商業主題自由切換）"]
        C1["SQLite 本機主庫 (<50ms 秒寫)<br/>3 秒自動批次同步＋離線安全護欄"]
        C2["標準 24 欄獨立系列引擎 (A–X)<br/>書架／追蹤／斷集全站即時連動"]
        C3["永久本機 WebP 封面圖庫<br/>雙幣預算＋台銀即時匯率＋行事曆"]
    end

    subgraph Cloud["☁️ 個人 Google 試算表（Apps Script v4.7.0）"]
        G1["4 張標準 24 欄工作表 (A–X)<br/>＋ 隱藏系統分頁與雙邊 🔒 保護鎖"]
        G2["📱 行動 5 分頁全功能 App (?page=mobile)<br/>4 大商業主題・0 消耗查書・書櫃檢視・封面快取"]
    end

    S1 --> C1
    S2 --> C1
    S3 --> Core
    C1 --> C2 --> C3
    Core <-->|"單次整表批次同步<br/>LockService 全域鎖"| G1
    G2 <--> G1
```

---

## ✨ 核心功能總覽

| 功能模組 | 核心能力 |
| :--- | :--- |
| **🎨 4 大商業級視覺主題 ＋ 版面自由混搭** | 電腦端與手機端同步內建 **4 套商業風格**（🏛️ 誠品・Apple Books 精品書店／⬛ Linear 現代 SaaS／🛍️ BOOK☆WALKER 數位書城／🌸 日系和風畫廊）× **🌙 深色／☀️ 淺色**（共 8 種風格組合）；電腦端額外支援 **頂部極簡底線導覽 ⇄ 左側導覽欄（Left Sidebar）** 與 **每日新書 📋 清單 ⇄ 🃏 大封面網格牆** 自由混搭、擬真書脊光澤與 **`Ctrl + K` 0ms 全域速查**。 |
| **🆕 9 大並發書源 ＋ 大字日曆磚 ＋ 電子新書對照** | 5 執行緒並發抓取誠品、金石堂、東立（含小說官方 `.ics` 行事曆）、台灣角川、青文、尖端、長鴻、台灣東販與博客來（Discord Bot 選配），並整合 **BOOK☆WALKER 電子新書比對**；每張書卡配備 **大字立體日曆磚（年份＋MM/DD＋星期／倒數）**、清晰眉標列、跨店省價差、`🎁 特裝快篩`、完結標示、特別關注鎏金置頂與官方分類黑名單。 |
| **📐 標準 24 欄獨立架構（A–X）＋ 全面 Local-First** | 原生 24 欄分離 **獨立 `X 系列名`**、`N 載體類型（實體書／電子書／實體+電子）`、閱讀進度、星等評分、書櫃位置、書況、借閱對象、社團、ISBN 與不可變系統 ID；日常寫入 `<50ms` 秒存本機 SQLite 並於 3 秒自動批次推送雲端，內建雙邊 **🔒 分頁保護鎖**、三道跨端防呆與 **♻️ 操作還原中心（本機 15 筆＋雲端回滾庫）**。 |
| **🖼️ 三視角四大分類藏書書架牆 ＋ 全入口批次修改屬性** | 支援 **📦 套書卡片（集數範圍、`⚠️ 缺集`、`🏁 完結`）⇄ 📖 單冊書架 ⇄ 🗄️ 實體書櫃地圖** 三視角與 **全部／輕小說／漫畫／同人本** 四大分區；支援 **☑️ 書架批次多選模式**（點套書自動全選整套）、**🛠️ 統一多欄位批次修改屬性視窗**（一次改分類／載體／閱讀／書櫃／書況／評分／系列名／出版社／作者／社團／版本，電腦與手機端全入口同步＋一鍵還原）、`🙈 安全模式` 模糊保護、同人簽名書右下角 **香檳鎏金 `✍️ 簽名` 收藏徽章**、四合一單本封面修正與 48 小時孤兒封面自動清理。 |
| **🔫 條碼連刷入庫 ＋ 跨 7 大書庫反查 ＋ 會場錄入** | 支援 **USB-COM（自動偵測 Cino F680）與 HID 雙模條碼槍**，提供 **手動確認／自動入庫（附誤刷復原）／測試純查** 三模式；並行反查誠品、金石堂、博客來、國圖 ISBN 庫、三民、讀冊 TAAZE 與 Google Books，並提供會場限定／同人誌快速錄入。 |
| **🧩 Chrome / Edge 伴侶擴充套件（3 大站點）** | 僅與本機 `127.0.0.1` 通訊、絕不存帳密：支援 **BOOK☆WALKER（台／日）** 書櫃／訂單／願望／電子新書同步（與實體書重疊自動升級為 **`📦+📱 雙版本`**），以及 **Melonbooks（哈密瓜）** 與 **Toranoana（虎之穴，含 R18）** 訂單匯入、社團簽名本提醒、商業書與同人社團分離、背景分段校正與已收社團新刊提醒；設定頁支援一鍵複製更新套件與嚴格版號驗證。 |
| **🎨 同人社團管理 ＋ 前後綴非破壞性隱藏** | 維護社團↔多筆名繪師對應與入手率；支援自訂與自動偵測 **同人書名前／後綴非破壞性隱藏（`*` 萬用字元，電腦＋手機同步生效、不改原表書名）**，並支援透過社團作品清單反查期間限定／簽名本一般版封面。 |
| **🧹 書名一致化整理 ＋ 🧩 系列合併精靈** | 一鍵統一不同來源造成的書名與集數格式差異（同步更新 `X 系列名`），內建 **疑似重複偵測＋安全單列刪除** 與 **同名系列合併精靈**。 |
| **📈 台幣／日圓雙幣統計 ＋ 🏦 台銀即時匯率 ＋ 📅 月曆** | 自動分計 **`NT$`** 與 **`¥`** 花費，支援自訂參考匯率與 **台灣銀行（BOT）牌告日圓匯率一鍵套用**；整合預算警戒、年度藏書回顧、積書率、30 天久借提醒、斷集點擊補登、完整 **24 欄 Excel（`.xlsx`）匯出** 與單本／縮小範圍 **`.ics` 行事曆匯出**。 |
| **📱 全功能 5 分頁行動 App（`?page=mobile`）** | 免裝 App 直接加入手機主畫面，支援深淺雙主題：**① `🖼️ 書架`**（4 大分類＋套書／單冊／輕量書櫃分層＋安全模糊＋封面右下角 `✍️ 簽名` 徽章＋首次讀取自動快取封面與自訂 `5–1024 MB` 上限＋24 欄編輯與安全刪除）、**② `🔍 查書`**（0 消耗離線掃碼／跳字模糊＋連網反查 7 大書庫）、**③ `🛒 待購`**（特裝快篩＋雙幣購物籃結帳＋同步新書）、**④ `📅 月曆`**（iOS `.ics` / Android Google 行事曆＋斷集偵測）、**⑤ `⚙️ 統計`**（雙幣消費與快取管理）。 |

---

## 🖼️ 介面預覽（100% 去識別化示範畫面）

### 電腦端介面

| 🔫 條碼三模式入庫與會場核對 | ✍️ 跨 7 大書庫完整度比對 |
| :---: | :---: |
| ![表單管理與條碼入庫](docs/images/tab2_sheet.png) | ![會場手動錄入與比對視窗](docs/images/tab2_verify_modal.png) |

| 🛒 待購買清單（發售分流・雙幣小計・比價） | ✏️ 單筆書籍 24 欄即時編輯與封面修正 |
| :---: | :---: |
| ![電子書待購買清單](docs/images/tab_wishlist_ebook.png) | ![單筆書籍即時編輯視窗](docs/images/tab_edit_modal.png) |

| 📚 已購買清單（載體分流・閱讀・書櫃・久借） | 📈 雙幣預算・台銀匯率・年度回顧・斷集補登 |
| :---: | :---: |
| ![獨立已購買清單](docs/images/tab3_purchased.png) | ![統計斷集月曆](docs/images/tab6_stats.png) |

| 📋 即時動作與背景作業 LOG | ⚙️ 系統設定（排程・規則・套件・雲端備份） |
| :---: | :---: |
| ![執行紀錄 LOG](docs/images/tab5_logs.png) | ![系統設定](docs/images/tab4_settings.png) |

### 手機端 5 分頁行動 App（`?page=mobile`）

| ⚡ 0 消耗條碼／模糊查書 | 🖼️ 書架牆與書櫃分層 | 🟢 查無自由選擇（免強連網） | 🛒 待購購物籃試算 |
| :---: | :---: | :---: | :---: |
| ![手機端命中待購](docs/images/mobile_1_wishlist.png) | ![手機端已購買總表](docs/images/mobile_2_purchased.png) | ![手機端查無紀錄自由選擇](docs/images/mobile_3_online_verify.png) | ![手機端待購購物籃](docs/images/mobile_4_basket.png) |

---

## 🛠️ 開發者：從原始碼執行與打包

```bash
# 1. 建立虛擬環境並安裝相依套件（Python 3.10+）
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# 2. 啟動本機網頁伺服器
python app.py

# 3. 執行自動化測試
pytest -c pytest.ini tests -q

# 4. 打包獨立 Windows 執行檔（產出至 dist/BookTracker/）
python build_exe.py
```

---

## 📁 專案結構

```text
BookTracker/
├── app.py                   # Flask / Waitress 本機伺服器（系統匣常駐・Local-First 引擎・排程與 API）
├── build_exe.py             # PyInstaller 打包腳本（一併封裝 scrapers/、gas/、browser_extension/）
├── core/                    # 核心模組（sync_engine、doujin、cover_vault、analytics、normalizer、organizer、photo_recognizer、calendar_ics、scheduler、barcode_scanner）
├── browser_extension/       # Chrome / Edge Manifest V3 伴侶擴充套件（Melonbooks・Toranoana・BOOK☆WALKER）
├── scrapers/                # 9 大外部可熱修爬蟲模組（修改 .py 即可熱重載，免重包 .exe）
├── gas/                     # Google Apps Script 橋接腳本（Code.gs）與部署教學（SETUP.md）
├── web/                     # 電腦端商業級深淺雙主題前端介面（index.html）
├── docs/                    # 完整圖文使用說明書與示範截圖
└── tests/                   # 90 項自動化測試套件（GitHub Actions CI 驗證）
```

---

<details>
<summary>📜 展開檢視版本更新紀錄（Changelog）</summary>

- **v4.7.0（2026-12-25）**：全入口統一書籍分類同步（備註結構化標籤 `[分類:輕小說/漫畫/同人本]` ＋ 系列預設分類雲端記憶，電腦端書架／已購／待購與手機端 `?page=mobile` 全面一致，手機編輯視窗亦支援切換分類）；新增 **🛠️ 統一多選批次修改屬性視窗**（支援一次修改分類、載體、閱讀進度、評分、書櫃位置、書況、獨立系列名、出版社、作者、社團、版本，附一鍵還原點）；藏書書架新增 **☑️ 批次多選模式**（點套書自動全選整套）與套書彈窗一鍵轉分類，已購清單新增分類快篩與分類徽章。
- **v4.6.0（2026-12-25）**：全面實裝 **4 大商業級視覺風格自由切換**（🏛️ 誠品・Apple Books 精品書店風／⬛ Linear・Notion 現代 SaaS 風／🛍️ BOOK☆WALKER 數位書城電商風／🌸 日系和風策展畫廊風）× **深淺雙色**（共 8 種組合，電腦端＋手機端同步支援）；新增 **頂部極簡底線導覽 ⇄ 左側導覽欄（Left Sidebar）** 骨架切換與 **每日新書 📋 清單 ⇄ 🃏 大封面書城網格牆** 自由混搭，全站導入克制按鈕層級、擬真書脊光澤與設定頁 4 主題畫廊卡片。
- **v4.5.1（2026-12-25，免重貼 GAS／免重載擴充套件）**：全面鎖死手動上傳／手動替換封面（`custom_cover_keys`）於背景校正、擴充套件校正與訂單匯入絕不覆蓋；書架升級 **「⚡ 高速補商業書封面」**（4 執行緒並發、無 20/100 本上限、優先直抓既有商品連結、自動排除同人本、每 10 張即時刷新書架並支援隨時暫停），與同人背景補圖互斥防呆不互搶。
- **v4.5.0（2026-12-25）**：商業級深色／淺色雙主題一鍵切換（電腦＋手機）、每日新書大字立體日曆磚與眉標列排版、全站 10 頁操作流程簡化（動態批次列、追蹤開關自動儲存、分區快跳導覽、書源健康摺疊摘要）、同人書架封面右下角香檳鎏金 `✍️ 簽名` 收藏徽章、手機端新增輕量「🗄️ 書櫃分層檢視」／套書缺集與完結徽章／待購 `🎁 特裝` 快篩與前後綴隱藏／編輯視窗補齊其餘書目欄位與安全刪除、修復手機端入庫補齊第 24 欄 `X 系列名` 與雙幣／雙版本統計，並以全新使用者視角全面重寫 README 與說明書。
- **v4.4.x（2026-12-25）**：24 欄獨立 `X 系列名` 全站動態連動、台幣／日圓雙幣統計與台灣銀行即時匯率、哈密瓜 R18 無遮罩封面與四階段背景校正（含社團作品清單反查簽名書封面）、同人前後綴非破壞性同步隱藏與自動儲存、單次整表高速批次同步、手機端首次讀取自動快取封面（自訂 `5–1024 MB`）、獨立 GAS 最新版號閘門、瀏覽器套件一鍵覆蓋更新與嚴格雙重版號驗證。
- **v4.3.x**：BOOK☆WALKER（台／日）伴侶擴充支援、`實體+電子` 雙版本、書架第 3 視角「實體書櫃地圖」、Beta 拍照辨識工作台、全面 Local-First 3 秒批次推送與三道跨端防呆。
- **v4.0.0 ～ v4.2.0**：Local-First SQLite 主庫、永久本機 WebP 封面圖庫與每日滴灌補圖、48 小時孤兒封面清理、藏書書架牆四大分類與安全模糊模式、同人社團管理與伴侶擴充套件、行動 5 分頁全功能 App 與 `.ics` 行事曆。
- **v3.0.0 ～ v3.0.5**：9 大書源並發爬蟲、7 大書庫 ISBN 反查、書名一致化整理與重複安全刪除、系列合併精靈、預算與年度回顧、`Ctrl+K` 全域速查與操作還原中心。

</details>

---

## 📄 授權條款

本專案採用 [MIT License](LICENSE) 授權。
