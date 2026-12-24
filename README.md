# 📚 BookTracker 追書小幫手

![Version](https://img.shields.io/badge/version-v4.0.0-blue?style=flat-square)
![GAS](https://img.shields.io/badge/Google%20Apps%20Script-v4.0.0-16a34a?style=flat-square)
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

## ✨ 核心功能亮點（v4.0.0・23 欄獨立化・Local-First 雙向防線・藏書書架牆・永久 WebP 封面・行動 5 分頁 App）

| 模組 | 特色說明 |
| :--- | :--- |
| **📐 完整 23 欄獨立化（A–W・自動無痛遷移）（v4.0.0）** | `備註` 欄（M 欄）100% 歸還純個人筆記！`載體類型（實體書／電子書）`、`閱讀進度`、`個人評分`、`書櫃位置`、`書況`、`借閱狀態`、`社團`、`ISBN`、`辨識鍵`、`系統ID` 全面獨立欄位；舊版 15 欄試算表升級 GAS v4.0.0 後自動拆出所有舊 `[...]` 標籤並依出版社規則補齊舊書載體與不可變 `系統ID`！ |
| **⚡ Local-First 本地優先主庫 ＋ 5 道雙向同步防線 ＋ 🔒 雙邊分頁保護鎖（v4.0.0）** | 電腦端編輯／借還直接秒寫本機 SQLite（`<50ms`），防抖批次推送雲端並於頂部顯示即時同步膠囊（`🟢 已同步雲端`／`🟡 待上傳 X 筆`／`🔴 離線暫存`）；內建 **不可變系統ID・主表唯一真理・欄位級 Patch 合併・`op_id` 冪等＋`LockService`・GAS v4.0.0 版本閘門** 5 道防線，搭配 3 張隱藏系統分頁（`_BookTracker同步日誌`／`_BookTracker雲端回滾庫`／`_BookTracker手機精簡索引`）、雙邊 **🔒 分頁保護鎖（待購放行 A 欄勾選）** 與 **異常消失列偵測一鍵補回**！ |
| **🖼️ 電腦端獨立「藏書書架牆」＋ 💾 永久本機 WebP 封面 ＋ 🐢 每日滴灌補舊書（v4.0.0）** | 全新獨立 `🖼️ 藏書書架牆` 分頁，預設採 **套書卡片堆疊**（可於設定改為單冊，1 鍵切換），支援 8 種欄位升降冪排序、多維篩選與點卡編輯 23 欄；封面自動壓縮保存於本機 `data/covers/*.webp`（永久免疫書店刪圖／403）；每日自動刷新後背景溫和滴灌補齊舊書缺漏封面與資料（預設每日 20 本可調、查無冷卻 30 天）；新書頁同步加入 **全站 0 筆防洗白＋單店保留舊快取＋瀏覽器 `localStorage` 兜底**，徹底告別久開變空白！ |
| **📱 全功能 5 分頁行動 App ＋ 📆 單本／縮小範圍 iOS & Android 行事曆（v4.0.0）** | 手機頁（`?page=mobile`）全面進化為底部 5 分頁 App：**① `🖼️ 書架`**（套書／單冊、完整排序篩選、可選開關 `IndexedDB` 封面快取＋上限 20/50/100MB、點擊編輯 23 欄與借還退回）、**② `🔍 查書`**（0 消耗掃碼／模糊查詢＋7 大書庫＋23 欄手動錄入）、**③ `🛒 待購`**（購物籃＋實體⇄電子互轉＋**`🆕 同步新書`**）、**④ `📅 月曆`**（單本點擊自動偵測 **iPhone Apple 行事曆 `.ics`／Android Google 行事曆**、縮小範圍／自訂勾選匯出 `.ics`＋**`🔍 藏書斷集偵測`**）、**⑤ `⚙️ 統計`**（預算／積書率／逾期借閱／封面快取與版本同步）！ |
| **🛡️ 全表單零遺失與一鍵補救（v3.0.5）＋ 🧹 書名整理與三道防呆刪除（v3.0.4）** | 完整保留 **♻️ 本機操作還原中心（最近 15 筆 Undo 回收筒）**、整理精靈疑似重複偵測與單列指紋刪除、逾時雲端版本戳自動對帳、追蹤系列 `🧩 已合併／✅ 已巡視` 標記、💜 追蹤續集淡紫高亮、🔕 LOG 錯誤確認關紅點、9 大並發書源、條碼槍三模式與 `Ctrl+K` 全域速查！ |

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
1. 前往本專案右側 **[Releases](../../releases)** 下載最新版的 `BookTracker_v4.0.0_Windows.zip` 並解壓縮。
2. 依 [gas/SETUP.md](gas/SETUP.md) 將 `gas/Code.gs`（v4.0.0）貼入 Google 試算表「擴充功能 → Apps Script」部署為網頁應用程式，取得 `/exec` 網址。
3. 雙擊 `BookTracker.exe`（自動開啟 `http://127.0.0.1:8765` 並常駐右下角系統匣），於 **⚙️ 外附模組與系統設定** 貼上 `/exec` 網址儲存並測試連線即可開始使用！

### 方式二：開發者（從原始碼執行與打包）
```bash
# 1. 建立虛擬環境並安裝相依套件
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# 2. 啟動本機網頁伺服器
python app.py

# 3. 執行完整自動化測試（49 項）
pytest -c pytest.ini tests -q

# 4. 打包獨立 Windows 執行檔（產出至 dist/BookTracker/）
python build_exe.py
```

---

## 📁 專案結構

```text
BookTracker/
├── app.py                   # Flask / Waitress 本機伺服器（APP_VERSION v4.0.0、Local-First、零筆防洗白、每日滴灌補舊書、封面與 .ics API）
├── build_exe.py             # PyInstaller 打包腳本（--onedir --noconsole）
├── core/                    # 核心引擎（sync_engine 本地優先雙向同步、cover_vault 永久 WebP 封面、calendar_ics 行事曆、23 欄解析、去重、統計、排程）
├── scrapers/                # ★ 9 大外部可熱修爬蟲模組（誠品、金石堂、博客來、東立、角川、青文、尖端、長鴻、台灣東販官網）
├── web/                     # 單頁式前端網頁介面（index.html・藏書書架牆、Sync Pill、23 欄編輯、單本/自訂 .ics 行事曆）
├── gas/
│   ├── Code.gs              # Google Apps Script v4.0.0（23 欄自動遷移＋3 張隱藏保護系統分頁＋分頁保護鎖＋op_id 冪等批次同步＋.ics 端點＋5 分頁行動 App）
│   └── SETUP.md             # Apps Script v4.0.0 部署、升級與行動 5 分頁 App 教學
├── docs/
│   ├── 使用說明書.md          # 完整圖文操作指南（v4.0.0）
│   └── images/              # 100% 去識別化功能截圖
├── tests/                   # 自動化單元與整合測試套件（49 項）
├── requirements.txt         # Python 相依套件清單
└── LICENSE                  # MIT License
```

> 🔒 **隱私安全保護**：個人設定 `config.json`、本機資料庫 `data/`、紀錄檔 `logs/` 與匯出檔 `exports/` 皆已寫入 `.gitignore`，絕不會納入版本控制。
