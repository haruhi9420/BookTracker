# BookTracker 追書伴侶（Chrome / Edge 擴充套件 v4.4.1）

本資料夾為 **Manifest V3 本機瀏覽器擴充套件**，專門搭配本機執行的 `BookTracker v4.4.1+` 使用，**所有資料 100% 僅在本機 `127.0.0.1` 與你的瀏覽器之間通訊，絕不傳送至任何第三方伺服器，絕不儲存任何帳號密碼**。

## 安裝與更新步驟（30 秒完成）
1. 在 Chrome 開啟 `chrome://extensions/`（或 Edge 開啟 `edge://extensions/`）。
2. 開啟右上角的 **「開發人員模式（Developer mode）」**。
3. 首次安裝：點擊 **「載入未封裝項目（Load unpacked）」**，選擇本 `browser_extension` 資料夾即可。
4. 舊版升級：在擴充套件卡片上點擊 **「重新載入（↻）」** 即立刻套用最新版本（含 BOOK☆WALKER 支援）。

## 支援站點與功能
* **📘 BOOK☆WALKER（台灣 `www.bookwalker.com.tw`、`member.bookwalker.com.tw` 與日本 `bookwalker.jp`）**
  * **已購書櫃（`/bookcase/available_book_list*`）**：自動支援單本檢視與系列檢視（清單模式自動解析完整書名、自動排除租借書 `/rent`），提供「📥 一鍵匯入本頁已購電子書」。
  * **訂單紀錄（`member.bookwalker.com.tw/order/list*`）**：自動讀取訂單明細、略過取消單與租借書，提供一鍵匯入已購電子書。
  * **願望清單（`/member/wishlist*`）**：一鍵同步至 BookTracker「📱 電子書待購買清單」。
  * **商品詳情頁（`/product/<ID>`）**：即時顯示「✅ 已購買／🛒 待購中」徽章與一鍵收錄。
  * **最新電子新書同步（`/search*`、`/block/*` 與 Popup「📘 一鍵同步 BW 最新電子新書」）**：透過個人已登入瀏覽器抓取最新電子輕小說與漫畫新刊傳回 BookTracker，自動與既有實體新書比對加上 **「📘 已有電子書 (BW) ↗」** 標示！
* **🍈 Melonbooks（哈密瓜書店 `www.melonbooks.co.jp`）與 🐯 Toranoana（虎之穴 `ec.toranoana.jp`，含 R18）**
  * 商品頁／社團頁：即時顯示「✅ 已購買／🛒 待購中／✍️ 簽名本模式提醒」，提供一鍵收錄，並嚴格區分 `サークル名`（同人社團 → `T 社團`）與 `出版社／レーベル`（商業成人漫畫 → `F 出版社`）。
  * 通常注文履歴／DL購入履歴：自動排除 `キャンセル` 取消單、自動讀取各商品詳情補齊 `作家名` 繪師與無遮罩 R18 封面後一鍵匯入，並於頁面自動偵測先前誤匯入的取消單提供一鍵安全剔除。
  * **🧹 背景分段校正既有哈密瓜／虎之穴書籍（Popup 內建・可關視窗）**：每 10 本即時存檔並覆蓋無遮罩 R18 封面，支援 `chrome.alarms` 防休眠續跑、圖示徽章進度顯示與手動暫停（亦可在 BookTracker 網頁「🎨 同人社團／作者」直接啟動本機背景校正）。
  * **低頻登入／R18 保活偵測 ＋ 已收社團新刊主動提醒**：過期自動暫停提醒、發現新刊自動通報 BookTracker 網頁專區（可選推播 Discord）。
