# 📚 BookTracker 追書小幫手

![Version](https://img.shields.io/badge/version-v3.0.5-blue?style=flat-square)
![GAS](https://img.shields.io/badge/Google%20Apps%20Script-v3.0.5-16a34a?style=flat-square)
![CI](https://github.com/haruhi9420/BookTracker/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0ea5e9?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-f59e0b?style=flat-square)

專為台灣漫畫與輕小說讀者設計的全方位新書自動追蹤、條碼連刷入庫、閱讀進度與書櫃收納管理、預算與年度回顧分析、以及 Google 試算表雲端藏書管家。

採用 **「無黑窗系統匣常駐 `.exe` ＋ 9 大書源並發可熱修 `scrapers/` 模組 ＋ Google Apps Script v3.0.5 雲端版本戳與全域防寫撞橋接」** 架構：
- **免安裝瀏覽器外掛**：所有試算表讀寫、單次批次寫入、雲端規則備份與手機離線查書皆透過個人 Google Apps Script 橋接完成。
- **外部模組可熱修**：未來任一書店網站改版時，只需修改 `scrapers/` 內對應的 `.py` 檔案並於網頁點「重新載入」，完全不用重新打包 `.exe`。
- **偏好集中於主程式目錄 ＋ 雲端規則備份**：條碼模式、系列分流、關注／黑名單等規則集中記憶於 `config.json`（不依賴瀏覽器），並支援 **一鍵匯出不含密鑰的純規則 JSON** 或 **備份至試算表隱藏分頁 `_BookTracker設定備份`** 輕鬆換機！

> 📖 **完整圖文指南**：[docs/使用說明書.md](docs/使用說明書.md) ｜ **Google 試算表部署教學**：[gas/SETUP.md](gas/SETUP.md)

![BookTracker v3.0.0 每日新書勾選主介面](docs/images/tab1_newbooks.png)

---

## ✨ 核心功能亮點（v3.0.5・全表單零遺失保護・♻️ 操作還原中心・逾時雲端自動對帳・整理精靈安全刪除）

| 模組 | 特色說明 |
| :--- | :--- |
| **🛡️ 全表單零遺失與一鍵補救（v3.0.5・全域鎖＋先寫清尾＋♻️ 還原中心＋逾時對帳）** | GAS 端所有寫入動作全面加上 **`LockService` 全域文件鎖**（防電腦與手機互蓋）與 **`safeRewriteSheetRows_` 先寫後清尾**（永不先清空整張表）；整理精靈「改名＋刪除」升級為單次原子請求杜絕半套；電腦端內建 **♻️ 操作還原中心（最近 15 筆操作快照／回收筒）**，誤刪書籍或改錯名／欄位皆可一鍵以完整 15 欄補回試算表；網路逾時／失敗自動與雲端版本戳對帳防重複送出！ |
| **🧹 書名／集數一致化整理精靈 ＋ 🗑️ 重複偵測與三道防呆安全刪除（v3.0.4）** | 於 `📚 已購買清單` 內即可同時「統一書名集數（預設 `系列名 (01)`）」並「**順手刪掉重複錄入書籍**」免跳出重搜！自動標示 **`⚠️ 疑似重複`** 並顯示日期／價格／ISBN／備註；採 **三道防呆確認**（步驟 2 標記即確認＋紅底刪除線隨時可 **`↩️ 取消`** → 步驟 3 頂部**醒目深紅框永久刪除警示專區＋強制核取方塊解鎖** → 紅底送出鈕＋最後彈窗確認）；GAS 端同步升級 **單列指紋精準刪除**（`_row`＋書名＋日期＋價格＋ISBN＋備註，嚴格最多刪 1 列），徹底杜絕同鍵重複書被一次誤刪兩本！ |
| **⭐ 追蹤系列「🧩 已合併／✅ 已巡視」雙邊標記 ＋ 💜 追蹤續集淡紫高亮（v3.0.3）** | 網頁 `⭐ 追蹤系列來源` 自動標示 **`🧩 已合併 (N)`**、支援單擊 **`✅ 已巡視`**（同步寫入 Google 試算表備註欄 `[已合併: ...]` 與 `[已巡視]`）並附 **`🔍 待巡視／已合併／已巡視`** 快篩膠囊與單列 **`🔎 查合併`** 捷徑；每日新書頁為追蹤續集加上醒目 **💜 淡紫色光暈高亮**！ |
| **🔔 自動／定時刷新 Discord 新書通知修復 ＋ 防洗版去重（v3.0.3）** | 修正背景自動刷新時追蹤續集與已入表書篩選欄位，確保 **👑 特別關注** 與 **💜 追蹤續集** 皆只推播尚未入表的新書、兩者並存不互吃，並內建 14 天每書去重防洗版！ |
| **🔍 跨 7 大書庫 ISBN 反查 ＋ Google CSE 預留接口（v3.0.2）** | 電腦端與手機端同步擴充 **國圖 ISBN 書目庫（`isbn.ncl.edu.tw`）・三民網路書店・讀冊生活 TAAZE・金石堂詳情頁直跳 JSON-LD・Google Books 降級重搜・誠品・openBD（日本）**！手機查無紀錄一鍵附 **`🔎 用 Google 搜尋此條碼 ↗`** 捷徑，並於設定頁預留 **Google Custom Search API（API Key + cx）** 選填備援接口。 |
| **⚡ 雲端版本戳（`sheet_revision`）零浪費雙端同步 ＋ 📱 手機 3 排查無即搜外部** | GAS 自動追蹤任何寫入與手動編輯版號；手機改用 `mobileCheckAndSync`（無變動 0 全表讀取）並提供 **`⚡ 純查表單`** ＋ **`🌐 查無即搜外部`**；電腦端 **0 背景輪詢**，切頁或刷碼時比對版本戳即時同步手機入庫！ |
| **🎨 7 項介面按鈕優化 ＋ 🔕 LOG 錯誤標記已確認 ＋ ⚡ 9 大書源・閱讀書櫃・預算年度回顧** | 設定頁底部 **`💾 一鍵儲存整個設定頁`**、表單修復工具折疊收納、智慧跳頁 `📊 開啟 Google 試算表 ↗`、待購全選批次列、LOG 單筆／全部 **`🔕 錯誤標記已確認（關閉紅點）`**，以及完整 9 大書源並發、閱讀書櫃久借、預算年度回顧與 `Ctrl+K` 全域速查！ |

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
1. 前往本專案右側 **[Releases](../../releases)** 下載最新版的 `BookTracker_v3.0.5_Windows.zip` 並解壓縮。
2. 依 [gas/SETUP.md](gas/SETUP.md) 將 `gas/Code.gs`（v3.0.5）貼入 Google 試算表「擴充功能 → Apps Script」部署為網頁應用程式，取得 `/exec` 網址。
3. 雙擊 `BookTracker.exe`（自動開啟 `http://127.0.0.1:8765` 並常駐右下角系統匣），於 **⚙️ 外附模組與系統設定** 貼上 `/exec` 網址儲存並測試連線即可開始使用！

### 方式二：開發者（從原始碼執行與打包）
```bash
# 1. 建立虛擬環境並安裝相依套件
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# 2. 啟動本機網頁伺服器
python app.py

# 3. 執行完整自動化測試（43 項）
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
│   ├── Code.gs              # Google Apps Script v3.0.5（全域文件鎖＋先寫後清尾安全寫回＋單次原子整理刪除＋完整列還原＋單列指紋刪除＋7 大 ISBN 書庫）
│   └── SETUP.md             # Apps Script 部署、升級與手機現場／展場離線查書教學
├── docs/
│   ├── 使用說明書.md          # 完整圖文操作指南（v3.0.5）
│   └── images/              # 100% 去識別化功能截圖
├── tests/                   # 自動化單元與整合測試套件
├── requirements.txt         # Python 相依套件清單
└── LICENSE                  # MIT License
```

> 🔒 **隱私安全保護**：個人設定 `config.json`、本機資料庫 `data/`、紀錄檔 `logs/` 與匯出檔 `exports/` 皆已寫入 `.gitignore`，絕不會納入版本控制。
