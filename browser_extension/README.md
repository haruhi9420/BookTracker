# BookTracker 同人追書伴侶（Chrome / Edge 擴充套件）

本資料夾為 **Manifest V3 本機瀏覽器擴充套件**，專門搭配本機執行的 `BookTracker v4.1.0+` 使用，**所有資料 100% 僅在本機 `127.0.0.1` 與你的瀏覽器之間通訊，絕不傳送至任何第三方伺服器**。

## 安裝步驟（30 秒完成）
1. 在 Chrome 開啟 `chrome://extensions/`（或 Edge 開啟 `edge://extensions/`）。
2. 開啟右上角的 **「開發人員模式（Developer mode）」**。
3. 點擊 **「載入未封裝項目（Load unpacked）」**，選擇本 `browser_extension` 資料夾即完成安裝！

## 支援站點與功能
* **Melonbooks（哈密瓜書店 `www.melonbooks.co.jp`）**
  * 商品頁：即時顯示「✅ 已購買／🛒 待購中／✍️ 已收藏此社團或作者作品 N 本（簽名本提醒）」，提供一鍵收錄至已購買／實體待購／電子待購。
  * 社團頁：自動補齊社團 ↔ 筆名／Pixiv／X 連結與作品目錄，並在每本書卡片標記已購／待購。
  * 通常注文履歴／DL購入履歴：提供「📥 一鍵匯入本頁已購書至 BookTracker」。
  * 關注社團／關注作者頁：提供「📌 一鍵同步至 BookTracker 社團表」。
* **Toranoana（虎之穴 `ec.toranoana.jp` 與 `ecs.toranoana.jp`，含 R18 站點）**
  * 商品頁、社團頁與 My Page 購買紀錄完整支援上述同等即時比對與一鍵匯入功能。
* **低頻安全背景慢爬（預設關閉）**：可在 BookTracker 網頁「🎨 同人社團／作者」分頁開啟，僅在瀏覽器未操作商店分頁超過閒置門檻時緩慢逐筆補齊社團與繪師資料。
