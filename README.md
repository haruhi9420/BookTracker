# 📚 BookTracker 追書小幫手

![Version](https://img.shields.io/badge/version-v3.0.1-blue?style=flat-square)
![GAS](https://img.shields.io/badge/Google%20Apps%20Script-v3.0.1-16a34a?style=flat-square)
![CI](https://github.com/haruhi9420/BookTracker/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0ea5e9?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-f59e0b?style=flat-square)

專為台灣漫畫與輕小說讀者設計的全方位新書自動追蹤、條碼連刷入庫、閱讀進度與書櫃收納管理、預算與年度回顧分析、以及 Google 試算表雲端藏書管家。

採用 **「無黑窗系統匣常駐 `.exe` ＋ 9 大書源並發可熱修 `scrapers/` 模組 ＋ Google Apps Script v3.0.1 雲端橋接」** 架構：
- **免安裝瀏覽器外掛**：所有試算表讀寫、單次批次寫入、雲端規則備份與手機離線查書皆透過個人 Google Apps Script 橋接完成。
- **外部模組可熱修**：未來任一書店網站改版時，只需修改 `scrapers/` 內對應的 `.py` 檔案並於網頁點「重新載入」，完全不用重新打包 `.exe`。
- **偏好集中於主程式目錄 ＋ 雲端規則備份**：條碼模式、系列分流、關注／黑名單等規則集中記憶於 `config.json`（不依賴瀏覽器），並支援 **一鍵匯出不含密鑰的純規則 JSON** 或 **備份至試算表隱藏分頁 `_BookTracker設定備份`** 輕鬆換機！

> 📖 **完整圖文指南**：[docs/使用說明書.md](docs/使用說明書.md) ｜ **Google 試算表部署教學**：[gas/SETUP.md](gas/SETUP.md)

![BookTracker v3.0.0 每日新書勾選主介面](docs/images/tab1_newbooks.png)

---

## ✨ 核心功能亮點（v3.0.1・手機 3 分頁零消耗快查 ＋ v3.0 全套 14 項大改版）

| 模組 | 特色說明 |
| :--- | :--- |
| **⚡ 9 大書源並發抓取（含東立小說行事曆）＋ 🏁 完結卷 & 🏷️ 跨店省 $XX** | **誠品・金石堂・博客來（Discord 唯讀 Bot）・東立（含小說官方 Google 行事曆 `.ics` 未來發售日與重試防逾時）・台灣角川・青文・尖端・長鴻・台灣東販官網** 9 大書源 5 執行緒並發抓取！新書卡片自動標示 **`🏁 完結卷`** 與 **`🏷️ 省 $XX` 跨店比價差**，搭配 **👑 特別關注**、**🚫 統合書店官方分類黑名單**與 4 層補圖。 |
| **🔗 試算表一鍵新分頁直達 ＋ 🗂️ 額外分頁自動偵測** | 頂部列、待購頁與已購頁新增 **`📊 開啟 Google 試算表 ↗`** 一鍵直開對應分頁！設定頁自動偵測試算表內所有自訂分頁，自由指定「🚫 忽略／⭐ 僅追蹤／🛒 併入待購／✅ 併入已購」，完全告別寫死分頁名稱！ |
| **📖 閱讀進度・★ 評分・🗄️ 書櫃位置・⏰ 30 天久借警示** | 以零破壞結構化標籤（`[未看]`/`[閱讀中]`/`[已讀]`、`[★1..5]`、`[櫃:位置]`、`[書況:...]`）完美相容既有 15 欄與 `[電子書]`/`[借出:...]`！已購清單提供點擊切換閱讀狀態、閱讀快篩、**批次設已讀／未看／書櫃**，借出超過 **30 天**自動亮橘色警訊！ |
| **💰 每月預算警戒 ＋ 🏆 年度藏書回顧（Year in Books）** | 設定每月購書預算上限，於待購與統計頁以進度條即時提醒（≥80% 黃燈／超標紅燈）；統計頁新增 **積書率（未看%）**、**特裝 vs 普通版花費**、**買逾半年未看積書提醒** 與可切換年份的 **`🏆 年度藏書回顧總結`**！ |
| **🏁 系列 4 狀態管理 ＋ 🧩 批次合併精靈（自訂名・確認清單・排除回溯）** | `⭐ 追蹤系列來源` 支援 **`📖 連載中／🏁 已完結／⏸️ 暫停／🗑️ 棄坑`**；疑似同名合併精靈支援 **☑️ 勾選批次合併、自由挑選名稱 A／B／✏️ 自訂最終顯示名稱、兩階段最終確認清單**，以及 **`🚫 非同系列（永不再提示）`＋ 隨時 ↩️ 回溯還原**！ |
| **🔎 `Ctrl + K` 全域跨分頁速查 ＋ ☑️ 單次 API 批次作業** | 任一畫面按 **`Ctrl + K`** 秒搜全系統（已購・實體／電子待購・新書・追蹤系列）並一鍵跳轉！待購與已購支援批次互轉／批次設閱讀與書櫃，底層透過 GAS v3.0.0 單次批次端點 1 次 HTTP 完成不卡頓！ |
| **📱 手機 3 分頁零消耗純本機查書 ＋ 🛍️ 待購購物籃 ＋ 📚 已購總表（GAS v3.0.1）** | 手機網頁（`?page=mobile`）升級為 **3 分頁（`🔍 查書／掃碼`・`🛒 待購買清單`・`📚 已購買清單`）**，採 **30 分鐘智慧本機快取**——條碼掃描、書名跳字模糊搜尋與滑看已購／待購**全程 0 系統查詢消耗**（斷網亦可用）！查無紀錄時可自由選擇 **`🌐 連網搜尋書店並核對錄入`** 或 **`✍️ 直接手動錄入（保留條碼免等連網）`**，錄入後即時寫入本機防重買快取！ |
| **☁️ 雲端規則備份還原 ＋ 🔫 條碼三模式 ＋ ✍️ 6 源會場錄入** | 支援匯出／匯入不含 Token 的純規則 JSON 與一鍵備份至試算表 `_BookTracker設定備份`；內建 Cino USB-COM／HID 條碼三模式防誤刷＋一鍵復原、6 源會場模糊比對錄入、獨立發售倒數 Discord Webhook、系統匣方案 A/B/C 與全系統版號單一來源統一。 |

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
1. 前往本專案右側 **[Releases](../../releases)** 下載最新版的 `BookTracker_v3.0.1_Windows.zip` 並解壓縮。
2. 依 [gas/SETUP.md](gas/SETUP.md) 將 `gas/Code.gs`（v3.0.1）貼入 Google 試算表「擴充功能 → Apps Script」部署為網頁應用程式，取得 `/exec` 網址。
3. 雙擊 `BookTracker.exe`（自動開啟 `http://127.0.0.1:8765` 並常駐右下角系統匣），於 **⚙️ 外附模組與系統設定** 貼上 `/exec` 網址儲存並測試連線即可開始使用！

### 方式二：開發者（從原始碼執行與打包）
```bash
# 1. 建立虛擬環境並安裝相依套件
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# 2. 啟動本機網頁伺服器
python app.py

# 3. 執行完整自動化測試（39 項）
pytest -c pytest.ini tests -q

# 4. 打包獨立 Windows 執行檔（產出至 dist/BookTracker/）
python build_exe.py
```

---

## 📁 專案結構

```text
BookTracker/
├── app.py                   # Flask / Waitress 本機伺服器（APP_VERSION 單一來源、9 源並發、全套 v3 API）
├── build_exe.py             # PyInstaller 打包腳本（--onedir --noconsole）
├── core/                    # 核心引擎（書名正規化與標籤、去重省價差、補圖、統計年度回顧、條碼槍、排程、LOG）
├── scrapers/                # ★ 9 大外部可熱修爬蟲模組（誠品、金石堂、博客來、東立、角川、青文、尖端、長鴻、台灣東販官網）
├── web/                     # 單頁式前端網頁介面（index.html・支援 Ctrl+K 全域速查與動態版號注入）
├── gas/
│   ├── Code.gs              # Google Apps Script v3.0.1（試算表橋接＋批次寫入＋動態分頁＋雲端規則備份＋手機 3 分頁零消耗本機快查）
│   └── SETUP.md             # Apps Script 部署、升級與手機現場／展場離線查書教學
├── docs/
│   ├── 使用說明書.md          # 完整圖文操作指南（v3.0.0）
│   └── images/              # 100% 去識別化功能截圖
├── tests/                   # 自動化單元與整合測試套件
├── requirements.txt         # Python 相依套件清單
└── LICENSE                  # MIT License
```

> 🔒 **隱私安全保護**：個人設定 `config.json`、本機資料庫 `data/`、紀錄檔 `logs/` 與匯出檔 `exports/` 皆已寫入 `.gitignore`，絕不會納入版本控制。
