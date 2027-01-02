---
name: booktracker-dev-workflow
description: >-
  BookTracker (v4.14 → v4.15 → v5.0+) architecture and development workflow skill.
  Use this skill whenever developing, refactoring, debugging, adding scrapers,
  modifying rules/sync/logging/SQLite/GAS/browser extension, running verification,
  or packaging BookTracker.exe in the BookTracker repository.
---

# BookTracker 開發流程與架構規範 Skill

本 Skill 定義 `BookTracker` 自 `v4.14` 邁向 `v5.0` 全方位收藏資訊庫的**標準開發程序、架構紅線、驗證方法與打包發布紀律**。

## 必讀設計文件（按需載入，節省上下文）

在著手任何結構調整、新增資料表、改動同步邏輯或新增 API 前，先依任務性質查閱對應設計文件：

- 目錄與模組歸屬：[01_目錄結構圖.md](../../../docs/architecture/01_目錄結構圖.md)
- 核心系統與同步流程：[02_系統流程圖.md](../../../docs/architecture/02_系統流程圖.md)
- 跨層依賴與各目錄關係：[03_關係表總表與各目錄關係表.md](../../../docs/architecture/03_關係表總表與各目錄關係表.md)
- 資料表／試算表／API 字典：[04_資料字典表.md](../../../docs/architecture/04_資料字典表.md)
- 分階段里程碑與驗收清單：[stage_runbook.md](./references/stage_runbook.md)

---

## 十一條不可違反的架構紅線（Hard Guardrails）

1. **單向依賴、禁止繞道**：
   - 所有雲端寫入一律經由 `core/sync_engine.py`（`CloudWriteGateway`），嚴禁在 `routes/` 或其他 `core/` 模組直呼 `gas.*` 寫入方法（由靜態測試守門）。
   - 所有外部主動通知推播（Windows 桌面氣泡、Discord Webhook、Telegram Bot 推播與書源模組異常明細告警）一律經由 `core/notifier.py`（`dispatch_notification` / `dispatch_release_countdown_notification` / `dispatch_scraper_health_alert`）統一發送，嚴禁任何路由或業務模組繞道直呼外部 Webhook（由靜態測試守門）。
   - 所有業務規則（書名、集數、嚴格簽名與完結旗標、系列、外傳、防重指紋、分流、商業社、創作者、前後綴）與 **11 套主題配色＋語意表面色槽（`core/rules/themes.py`）** 唯一真相源均為 `core/rules/`，前端／擴充套件／手機端改讀 `/api/rules/manifest`、雲端規則快照及由 `scripts/build_gas.py` 自動產出之 `web/css/themes.css`／`web/js/book_rules.js`／`mobile_src/styles.css`／`mobile_src/state.js`，禁止各自手寫重複規則常數、重複主題色票或行內深色底色。
2. **設定與資料嚴格分離**：
   - `config.json` 僅放純設定與本機密鑰（約 5 KB）；所有業務與狀態資料存 SQLite 正規化表（WAL 模式 ＋ `schema_version`）。
   - `config.legacy.json` 嚴格唯讀保留作為雙軌備份，絕不雙寫。
3. **不可變 ID ＋ 完整保留 8 道回滾防線**：
   - 跨表關聯一律使用 `系統ID`（`record_id`）、`circle_id`、`person_id`、`signature_id`，改書名或改名永不脫鉤。
   - 任何破壞性／覆寫性操作必先留存本機 `undo_snapshots` 與雲端 `_BookTracker雲端回滾庫`；雲端寫入必帶 `op_id` 冪等檢查；拉取雲端前必先推完佇列（Flush-Before-Pull）且雲端拉回資料標記 `source=cloud` 防迴圈。
4. **高併發非阻塞原則**：
   - API 寫入完成 SQLite 交易並排入寫入閘道後**立即回應**，絕不在 HTTP handler 卡等 GAS 回應。
   - 高頻讀取（如 `/api/doujin/match`）優先命中 `MemoryIndex` 常駐快取（版本號異動才重建）。
   - 背景長任務統一由 `core/job_manager.py` 調度並經由 `routes/jobs.py`（`/api/jobs/*`）統一查詢與停止，嚴禁私建全域 `JOBS` 字典、禁止在 `app.py` 定義重複被遮蔽路由，也禁止再新增臨時裸 `threading.Thread`（由 `test_guard_no_duplicate_flask_routes` 與 `test_guard_no_legacy_jobs_dict_bypass` 靜態守門）。
5. **全動作模組化 LOG ＋ 逐筆明細紀律 ＋ 大小封存**：
   - 強制使用標準 12 模組枚舉與 `<模組>.<實體>.<動詞>` 動作代碼，背景鏈延續同一 `trace_id`。
   - **批次作業 LOG 強制逐筆明細（v5.0.3 硬規則）**：凡批次下載封面、滴灌補圖、統一補齊、匯入或同步等批次作業，**必須**於 `details` 詳列每一筆失敗項目的「書名、來源、ISBN／網址與確切失敗原因」；已有／略過項目採「總數＋折疊明細」；進入低頻冷卻退避的歷史失敗項目仍須於每次執行 LOG **誠實回報未修復數**，直至修復或由使用者明確設為永久跳過，嚴禁只報總數不報明細或報喜不報憂。
   - 單檔上限預設 `50 MB`、封存總量預設 `500 MB`（壓縮 `.zip` 存 `logs/archive/`），記憶體僅常駐最新 2,000 筆熱紀錄；**LOG 與封存檔絕不上傳 Google 試算表**。
6. **外掛書源與書目查詢模組熱抽換 ＋ 監控真實來源原則**：
   - 商業書店新書模組（`MODULE_KIND = "bookstore"`）與通用書目／ISBN 查詢庫（`MODULE_KIND = "catalog"`，如 `ncl_isbn`/`sanmin`/`taaze`/`openbd`/`google_books`）放 `scrapers/*.py`，同人／收藏站點放 `scrapers/doujin/*.py`，打包時複製於 `BookTracker.exe` 同層，改版免重包 EXE；禁止再將外部書目查詢邏輯寫死在 `app.py` 內。
   - **監控真實來源原則（v5.0.6 硬規則）**：書源狀態監控只有真的從該目標站點（直連或瀏覽器伴侶套件代抓該站）取得資料時才亮綠燈（`warning: ""`）；若皆無法取得，必須誠實回傳告警維持監控有效，**嚴禁拿其他書店資料冒充補位掩蓋告警**。
7. **隱私實體隔離與 100% 去識別化**：
   - `visibility=private`（🔒 不可公開）簽名強制分流至隱藏鎖定分頁 `_簽名收藏_私密` 與本機隔離目錄 `data/media/collection_private/`；「🛡️ 公開展示模式」與乾淨分享包強制排除私密資料與密鑰。
   - 程式碼、測試、文件、截圖與 Git 提交一律 **100% 去識別化**，嚴禁出現個人書名、社團名、Token 或私人網址。
8. **安全作業與打包紀律**：
   - 改動程式碼前確認需求與方案已獲使用者核准。
   - 打包 EXE 前必須檢查 `BookTracker.exe` 是否執行中；**僅於當回合已獲使用者明確核准打包（或明確同意關閉）時**，可呼叫本機安全優雅關機對口 `POST http://127.0.0.1:8765/api/system/shutdown`（先沖刷 SQLite 與佇列後正常結束）並等待最多 8 秒確認程序退出；若為舊版無此對口或逾時未退出，仍須請使用者手動關閉，**嚴禁暴力執行 `Stop-Process -Force` 或 `taskkill /F`，亦嚴禁自動啟動 `BookTracker.exe`**。
   - 僅於使用者明確要求時才 `git push` 或發布 GitHub Release。
9. **版號、詳細頂部註解與開發文件內部資料嚴格同步規則（強制執行，自動化守門）**：
   - **任何位置只要有實質程式碼修改（含測試期二次修補），對應元件就「必須」同步進版號**，嚴禁改了程式碼卻沿用舊版號（否則已部署過前版 GAS 的使用者不會跳出版本升級警告）：
     - 修改主程式或爬蟲（`app.py`、`core/`、`routes/`、`web/`、`scrapers/`）→ 必升 `app.py` 的 `APP_VERSION`、`web/index.html` 頁首版號與靜態腳本快取參數（若為外掛爬蟲改動亦同步更新該模組 `SCRAPER_VERSION`／版號標註）；
     - 修改瀏覽器擴充套件（`browser_extension/*`）→ 必升 `browser_extension/manifest.json` 的 `version`（並同步至 `dist/BookTracker/browser_extension/`，確保設定頁正確亮更新提醒）；
     - 修改雲端腳本或手機端（`gas/Code.gs`、`mobile_src/*`）→ 必升 `GAS_VERSION` 與 `REQUIRED_GAS_VERSION`；
   - **詳細頂部註解與介面欄位文案強制同步**：修改對應元件進版時，**必須同步更新 `gas/Code.gs` 檔案頂部詳細標頭註解版號與變更摘要、`mobile_src/*` 各檔頂部版本註解、各模組檔頭功能註解，以及 `web/index.html` 的標準欄位數文案（目前為 29 欄）**，由 `test_guard_all_component_versions_aligned` 於每次 `pytest` 強制檢查，漏改註解直接紅燈攔截！
   - **開發文件內部所屬資料強制同步更新（零漏改、零舊數據殘留）**：凡於開發中新增、修改、改名或調整任一 Blueprint、模組、爬蟲、路由、設定鍵、流程或互動模式，**必須在同一次提交內同步更新四份開發架構文件內部所有對應資料、計數與功能描述**：
     - `docs/architecture/01_目錄結構圖.md`：檔案樹清單、Blueprint 總數（`全部 N 支 Blueprint`）、各檔案職責註解；
     - `docs/architecture/02_系統流程圖.md`：流程圖節點、通道分支與最新互動機制；
     - `docs/architecture/03_關係表總表與各目錄關係表.md`：各目錄模組表、上游依賴、下游呼叫者、API 前綴與功能說明；
     - `docs/architecture/04_資料字典表.md`：全部 SQLite／試算表欄位、`config.json` 設定鍵、REST API 端點、GAS `action` 與跨層契約名詞；
     嚴禁只改其中一兩份文件或留下過時的模組數量與舊版互動文案（由 `test_guard_architecture_docs_no_obsolete_names_and_sync_routes` 與 `test_guard_data_dictionary_completeness` 雙向守門）。
10. **契約名詞零缺漏與資料字典雙向強制守門（Canonical Contract & Data Dictionary Guard）**：
    - 凡撰寫跨層呼叫——包含 **Outbox `op` 鍵與操作值**（必用 `"op"`，嚴禁 `"op_type"`）、**書籍 `updates` 英文鍵**（27 鍵對應 `applyUpdatesToRow_`）、**GAS `doPost` `action`**、**SQLite 資料表／欄位**、**Google 試算表公開與隱藏分頁名**、**`config.json` 鍵名**、**前後端／擴充套件 `/api/*` 路由**——**寫程式前必須先查閱 `docs/architecture/04_資料字典表.md` 使用完全一致的標準名詞**，嚴禁憑記憶手寫或自創別名。
    - **名詞有使用就必須寫入資料字典表**：只要新增或調整任一資料表、欄位、設定鍵、GAS action、Outbox op、隱藏分頁或 REST API 端點，**必須在同一次提交內同步登錄於 `docs/architecture/04_資料字典表.md`**，供後續所有模組與開發者對照。
    - **自動化強制守門**：所有跨層契約與資料字典完整性均由 `tests/test_architecture_guards.py` 於每次 `pytest` 自動驗證，任何未對應名詞或漏登錄於字典表的項目皆會直接讓測試失敗、禁止進入提交與打包。
    - **7 大變動連動節點全檢核（Ripple-Effect Matrix）**：修改任何功能、欄位、資料表、寫入路由、匯入入口、隱私資料、外掛套件或前端 UI 區塊時，必須逐項核對 `docs/architecture/03_關係表總表與各目錄關係表.md` 的〈全系統 7 大變動連動節點矩陣〉（包含 Excel 匯出欄位、乾淨分享包排除、`_SHEET_MUTATING_PATHS` 版本閘門、Tombstone 墓碑查重與 `.quick-jump-bar` 快速導航連動），嚴禁只改單點遺漏連動！
11. **擴表／新分頁首次啟動自動雲端同步紀律（Auto Cloud Sync on Schema Expansion）**：
    - **只要經過使用者核准新增或升級任一 SQLite 資料表或雲端試算表分頁**（例如 `創作人主檔`、`_人物外部ID`、`簽名收藏`、`_簽名收藏_私密`、`同人社團` 等），**必須在程式啟動後（且雲端 GAS 版本核對通過時）自動在背景完成首次雲端寫入與備份**（透過 `collection_cloud_synced_schema_v` 等版本戳判定，確保第一次重啟即自動建立並同步資料），且後續每次異動自動同步至雲端。
    - **一律走 `CloudWriteGateway` 通道**：上述首次同步與後續防抖自動同步，**必須全部透過 `CloudWriteGateway`（如 P3 `hidden_table` 通道）入列排程、同表折疊與失敗退避重試**，嚴禁另開獨立 `threading.Timer` 繞道直呼 `gas.*`；對應重型／整表 GAS action 必納入 `core/gas_client.py` `_HEAVY_WRITE_ACTIONS`（`120s` 逾時且停重試防疊鎖），且 GAS 單表同步一律使用單頁輕量鎖 `ensureSingleSheetProtected_(sh)`（禁止重掃全表 `setSheetProtection_(true)`）。
    - **嚴禁**在新增或擴充表單後，把初次同步藏在手動按鈕裡讓使用者自行尋找點擊，等同沒有雲端備份！

---

## 標準 6 步開發作業流程

### 步驟 1：變更前落點、影響評估與反向消費端盤點
1. 對照 `01_目錄結構圖.md`、`03_關係表總表與各目錄關係表.md` 與 `04_資料字典表.md`，確定本次修改歸屬的 Blueprint、Repository、Rule 或 Scraper，並**核對將使用的全部契約名詞（`op`、`updates` 鍵、GAS `action`、分頁名、API 路徑）**；若有新增名詞，同步規劃寫入 `04_資料字典表.md`。
2. **反向關聯消費端盤點（Reverse Consumer Check，強制執行）**：凡新增或修改任一核心領域資料／規則（如系列關係、作品群組、決策紀錄、創作者、簽名、封面佔位、書源），寫程式前**必須反向盤點全系統所有會讀取、聚類、篩選或展示該資料的既有入口**（例如：動系列關係必連查「書名一致化聚類 `find_similar_book_groups`」、「斷集偵測」、「書架套書卡片」、「追蹤系列」與「手機端」），並將新建立的雙向連動補進 `02_系統流程圖.md` 與 `03_關係表總表與各目錄關係表.md`。
3. 確認是否涉及（**遵循紅線 #9：凡有改動必升對應元件版號**）：
   - **主程式異動**：必升 `APP_VERSION` 與 `web/index.html` 頁首版號。
   - **SQLite Schema 異動**：須在 `core/db/migrations.py` 新增遞增版本遷移腳本（升級前自動備份舊 DB）。
   - **GAS 契約異動**：凡修改 `gas/Code.gs` 必升 `GAS_VERSION` 與 `REQUIRED_GAS_VERSION`；新增隱藏分頁必呼叫 `hideSheet()` 並納入 `setSheetProtection_()`。
   - **擴充套件異動**：凡修改 `browser_extension/` 任一檔案，必升 `browser_extension/manifest.json` 版號並同步至 `dist/BookTracker/browser_extension/`（獨立於 `APP_VERSION` 解綁判定）。

### 步驟 2：依固定分層順序實作（由底向上）
1. **規則層（`core/rules/`）**：實作純函式規則並補齊 `tests/test_rules_golden.py` 標準對照案例。
2. **資料層（`core/db/`）**：補齊 Migration、Repository 方法與 `MemoryIndex` 版本失效觸發點。
3. **核心服務與外掛（`core/`、`scrapers/`）**：寫入雲端走 `CloudWriteGateway`、長任務走 `JobManager`、動作寫標準模組 LOG。
4. **路由層（`routes/`）**：掛入對應 Blueprint，套用統一審計裝飾器與 JSON 錯誤處理，禁止繼續往 `app.py` 堆業務邏輯。
5. **前端與擴充套件（`web/js/`、`browser_extension/`）**：新功能寫入獨立 `web/js/*.js`（零編譯原生 JS）；擴充套件透過 `common.js` 讀取 `/api/rules/manifest`、經 `background.js` 佇列發送請求並透過 `/api/logs/ingest` 回報異常。
6. **雲端腳本與手機端（`mobile_src/` → `scripts/build_gas.py` → `gas/Code.gs`）**：修改手機端一律改 `mobile_src/` 再執行 `python scripts/build_gas.py` 編譯寫入 `gas/Code.gs`（禁止手改編譯區塊，由 `test_guard_mobile_src_synced_with_gas_code_gs` 守門）；跨端（前端／手機／擴充套件 ↔ Python／GAS）呼叫實作後，**必須逐一實證比對目標函式的參數名稱、參數順序與列舉值**（如 `destMode`、中文分頁名、`updates` 鍵）並補自動化契約測試。

### 步驟 3：多層自動化驗證（缺一不可）
1. **Python 單元、整合與架構守門測試**：
   ```powershell
   c:\Users\User\Documents\Antigravity\BookTracker\.venv\Scripts\python.exe -m pytest c:\Users\User\Documents\Antigravity\BookTracker\tests -q
   ```
2. **真實 V8 JavaScript 語法檢查**（無需 Node，使用無頭 Chrome/Edge V8 檢查 `browser_extension/*.js`、`web/js/*.js`、`gas/Code.gs`）：
   ```powershell
   c:\Users\User\Documents\Antigravity\BookTracker\.venv\Scripts\python.exe c:\Users\User\Documents\Antigravity\BookTracker\.agents\skills\booktracker-dev-workflow\scripts\verify_v8_js.py
   ```
3. **DOM／介面實測**：凡新增或修改書店解析器／重要 UI，透過瀏覽器驗證實際 DOM 結構與淺色／深色主題可讀性。

### 步驟 4：開發文件同步檢核、本機提交與去識別化稽核
1. 依紅線 #9 與 #10 逐檔檢核 `01`～`04` 開發架構文件內部所屬資料（檔案樹、Blueprint／模組總數、流程節點、依賴關係描述、設定鍵與 API 契約）及檔案頂部詳細註解均已與最新程式碼 100% 同步。
2. 檢查 `git diff` 確認無硬編碼個人資料、無 `config.json` 或 `data/` 被誤加入版控。
3. 依功能小步提交本地 Git commit；若長期暫緩推送 GitHub，可另存一份 `git bundle` 離線備份檔至專案外安全路徑。

### 步驟 5：本機打包 `BookTracker.exe`（打包前一律先徵詢使用者確認）
1. **打包前先確認**：除非當回合使用者已明確要求打包，否則修改與驗證完成後**先向使用者回報結果並徵詢確認**，經核准再執行打包（即使 `BookTracker.exe` 當下未執行亦同）。
2. 檢查執行狀態：
   ```powershell
   Get-Process -Name BookTracker -ErrorAction SilentlyContinue | Select-Object Id, ProcessName, Path
   ```
2. 若仍在執行：
   - 若當回合**已獲使用者核准打包**，優先呼叫安全優雅關機對口（僅限 `127.0.0.1`，先沖刷佇列再退出）並等待最多 8 秒複檢程序已結束：
     ```powershell
     Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8765/api/system/shutdown" -ContentType "application/json" -Body '{"reason":"authorized_packaging"}'
     ```
   - 若為舊版無此對口、呼叫失敗或逾時仍未退出，**請使用者手動關閉**並等待確認，**絕不執行 `Stop-Process -Force` 或 `taskkill /F`**。
3. 確認已關閉後執行打包並驗證輸出與既有資料保留：
   ```powershell
   c:\Users\User\Documents\Antigravity\BookTracker\.venv\Scripts\python.exe c:\Users\User\Documents\Antigravity\BookTracker\build_exe.py
   ```

### 步驟 6：更新文件與發布 GitHub（僅於使用者明確指示時）
1. 同步更新 `README.md`、`docs/使用說明書.md`、`docs/BookTracker_使用說明書.pdf`、`gas/SETUP.md`、`browser_extension/README.md`。
2. 推送至 `origin/main` 並確認 GitHub Actions CI 全綠後，再打包 Windows Release ZIP 並建立／更新 GitHub Release。

---

## 常見開發情境速查

| 情境 | 標準作法 |
|---|---|
| **新增商業／同人書店爬蟲** | 商業放 `scrapers/<store>.py`、同人放 `scrapers/doujin/<site>.py`（繼承 `DoujinScraperBase`）→ 補解析單元測試 → `build_exe.py` 自動隨附，改版免重包 EXE。 |
| **新增業務規則** | 寫入 `core/rules/<domain>.py` → 輸出至 `export_manifest()` → 補 Golden Test → 前端與套件自動吃新規則。 |
| **新增 SQLite 資料表與雲端備份分頁** | `04_資料字典表.md` 補定義 → `core/db/migrations.py` 加版本遷移 → 新增 `repositories/<name>_repo.py` → 寫入經 `CloudWriteGateway` → `gas/Code.gs` 補隱藏鎖定分頁。 |
| **新增背景長任務** | 註冊至 `core/job_manager.py`（設定互斥資源鎖與進度回報）→ 路由透過 `/api/jobs/*` 查詢／暫停 → 全程沿用 `trace_id` 寫 LOG。 |
| **新增收藏館大類（如簽名／周邊）** | 以 `persons` 人物主檔為樞紐 → 實拍圖分流至 `media_vault` 的 `collection_public/` 與 `collection_private/` → UI 實作「🛡️ 公開展示模式」濾除私密項。 |
