# BookTracker 分階段開發里程碑與驗收檢核清單

本清單彙整已定案之 **第 0 階段（`0-A / 0-B / 0-C`）→ 第 1 階段 → 第 2 階段** 執行順序、鎖定決策與每一步驗收條件。

---

## 已鎖定決策備忘

- **推進節奏**：`0-A` → `0-B` → `0-C`（`v4.14.0` 完成驗收後推 GitHub）→ 第 1 階段（`v4.15.0`）→ 第 2 階段（`v5.0.0`）。
- **主書單欄數**：升級至 **28 欄（新增 `AB 作品群組`）**。
- **簽名隱私分流**：`🌐 可公開` → 公開鎖定分頁 `簽名收藏`（`v4.14` 預建先隱藏，`v5.0` 啟用顯示）；`🔒 不可公開` → 隱藏鎖定分頁 `_簽名收藏_私密`，實拍圖隔離於 `data/media/collection_private/`。
- **Google Drive 每日備份**：每日產出精簡 SQLite 快照（排除 `latest_fetch`/`enrich_cache`），本機留 **7 份**、Google Drive 留 **30 份**，超過 **4 MB** 採分塊上傳，支援選配 **AES-256 密碼加密**（不含 `config.json` 密鑰）。
- **LOG 分割封存**：單檔預設 **`50 MB`**、封存總量預設 **`500 MB`**（`.zip` 含 `.jsonl`＋`.log`），記憶體僅常駐最新 2,000 筆熱紀錄，滿載預設「自動刪最舊並寫警示 LOG」（設定頁可切換為僅提醒）。
- **雙軌備份**：`v4.14` 期間保留唯讀 `config.legacy.json`（絕不雙寫），開工前先做完整備份與 `git bundle` 離線備份。

---

## 第 0 階段（`v4.14.0`）：地基與 API 化重構

### 里程碑 `0-A`：SQLite 瘦身 ＋ 寫入閘道 ＋ 多社團不卡頓
- [ ] 建立開工前保護：備份 `v4.13.1` 執行檔與 `config.json`，產出本機離線 `git bundle`。
- [ ] 建立 `core/db/`（`connection.py`、`migrations.py`、`memory_index.py`、`legacy_migrator.py`、各 `repositories/`）。
- [ ] 實作 `config.json`（~385 KB → ~5 KB）自動搬遷至 SQLite 並產出唯讀 `config.legacy.json` 與筆數驗證。
- [ ] 升級 `core/sync_engine.py` 為 `CloudWriteGateway`（單一寫入 Worker、P1~P4、快照摺疊、`source=cloud` 防迴圈、斷路器、半斷線 `op_id` 冪等、保留 8 道既有回滾防線）。
- [ ] 提升 Waitress 至 20 執行緒；擴充套件 `background.js` 實作併發佇列（上限 3）＋ 1 秒微批次合併 ＋ 退避重試。
- [ ] **驗收門檻**：既有 122 項測試 ＋ `test_db_migration.py` ＋ `test_sync_gateway.py` 全綠；本機打包 EXE 實測同時開啟多個哈密瓜社團頁流暢不卡頓。

### 里程碑 `0-B`：規則引擎 ＋ 同人爬蟲外掛 ＋ 模組化 LOG 中心
- [ ] 建立 `core/rules/` 8 支子模組與 `GET /api/rules/manifest`、`POST /api/rules/evaluate`。
- [ ] 建立 `tests/test_rules_golden.py`（去識別化標準對照測試表）。
- [ ] 拆出外附 `scrapers/doujin/melonbooks.py`、`toranoana.py`，更新 `scraper_loader.py` 與 `build_exe.py` 打包複製。
- [ ] 抽出 `browser_extension/common.js`（改讀 `/api/rules/manifest` 並對接 `/api/logs/ingest`）。
- [ ] 升級 `core/logger.py`：12 大標準模組、`trace_id`、2,000 筆熱快取、50 MB 分割／500 MB `.zip` 封存、串流搜尋舊封存檔，以及 `web/js/logs_center.js`。
- [ ] **驗收門檻**：`pytest`（含 `test_rules_golden.py`、`test_doujin_scrapers.py`、`test_logger_rotation.py`）＋ `verify_v8_js.py` 全綠；本機打包 EXE 驗收 LOG 中心與套件規則同步。

### 里程碑 `0-C`：架構拆分 ＋ GAS `v4.14.0` 一次到位 ＋ Google Drive 備份
- [ ] 建立 `core/job_manager.py`（整合 49 處臨時執行緒）、`core/book_lookup.py`、`core/export_service.py`、`core/media_vault.py`。
- [ ] 拆分 `app.py` 至 `routes/*.py` Blueprints（`app.py` 瘦身至 < 300 行），啟用 `tests/test_architecture_guards.py` 靜態守門測試。
- [ ] 升級 `gas/Code.gs` 至 `v4.14.0`（28 欄 `AB 作品群組`、全部隱藏鎖定備份分頁、`簽名收藏` 預建先隱藏、手機端改讀規則表、`DriveApp` 4 MB 分塊備份）。
- [ ] 完成 `web/js/sync_panel.js` 與 `web/js/rules_preview.js`（Drive 每日備份、選配 AES-256 加密與本機解密還原）。
- [ ] **驗收與發布門檻**：全套 `pytest` ＋ `verify_v8_js.py` 全綠 → 打包 `v4.14.0` EXE 驗收 → 更新 `README.md`、`docs/使用說明書.md`、`docs/BookTracker_使用說明書.pdf`、`gas/SETUP.md` → 連同 `v4.13.1` 推送 GitHub 並發布 Release。

---

## 第 1 階段（`v4.15.0`）：🧭 系列關係中心
- [ ] 合併「書名一致化」與「疑似同名系列」為 `routes/series.py` ＋ `web/js/series_hub.js`。
- [ ] 上線實體＋BOOK☆WALKER「🔗 合併為同一本（`實體+電子`）」與 `source_links` 來源指紋／Tombstone 永久防重。
- [ ] 上線「作品群組（`AB 作品群組` ＋ `_系列關係` 外傳類型）」，書架與追蹤支援群組顯示且不干擾斷集警報。
- [ ] 上線 `decisions` 決策紀錄（`record_id + title_hash`），根治已整理書籍重複出現。
- [ ] 上線「🩺 資料健康檢查頁」；移除過渡期 `config.legacy.json`（經使用者確認後）。

---

## 第 2 階段（`v5.0.0`）：👤 創作人共通樞紐 ＋ ✍️ 簽名收藏館
- [ ] 上線 `routes/collection.py` ＋ `web/js/collection_hub.js`。
- [ ] 上線 👤 創作人共通樞紐（從書單與同人社團產出「只建議、不自動合併」初稿；任何位置點擊人名開啟一站式三區展示牆；支援合併同人與拆分同名不同人）。
- [ ] 上線 ✍️ 簽名收藏館（10 大內建身分＋自訂、多人聯簽、舊 `簽名書` 一鍵轉換連動、🌐 可公開／🔒 不可公開隱私分流、一鍵「🛡️ 公開展示模式」、`collection_private/` 實體隔離）。
- [ ] 取消隱藏 Google 試算表 `簽名收藏` 公開分頁（`_簽名收藏_私密` 維持隱藏鎖定）；選配增量實拍照片雲端備份。
