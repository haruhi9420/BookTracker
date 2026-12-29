# 外附書店爬蟲模組說明（`scrapers/`）

此資料夾內的所有 `.py` 檔案（非 `_` 開頭）會在執行 `BookTracker.exe` 時**動態載入**並以 **5 執行緒並行抓取**。  
當某一家網路書店或出版社官網改版時，你**不需要重新打包 `.exe`**，只需要用記事本或任意編輯器修改對應的 `.py` 檔案，然後在程式 **⚙️ 外附模組與系統設定** 按下 **「♻️ 重新載入外部模組」** 即可立即熱套用！

## 內建 11 個外附書源模組（整合為 10 大書源）

| 模組檔案 | 書源名稱 | 說明 |
| :--- | :--- | :--- |
| `books.py` | 博客來 | 博客來直爬模組（與 `discord_books.py` 及瀏覽器伴侶套件自動整併為單一「博客來」書源，任一管道有資料即亮綠燈） |
| `discord_books.py` | 博客來（Discord 速報） | 透過官方唯讀 Discord Bot 讀取博客來速報 Embed，未設定 Token／頻道時自動靜默跳過，並交由瀏覽器伴侶套件自動補全詳情 |
| `eslite.py` | 誠品線上 | 誠品輕小說與漫畫新書 API |
| `kingstone.py` | 金石堂 | 金石堂輕小說與漫畫新書清單 |
| `tcsb.py` | 墊腳石 | 墊腳石 `/api/products` 商品 API ＋ SSR `銷售重點` 6 執行緒快取補齊（`v1.1.0` 支援 13 碼 ISBN 與台灣特裝版 `471` 條碼，與台灣角川官網自動去重） |
| `tongli_official.py` | 東立官網 | 東立本月新書、預定出書表與輕小說官方 `.ics` 行事曆 |
| `kadokawa_official.py` | 台灣角川官網 | 台灣角川官方新刊、預購與特裝版資訊 |
| `chingwin_official.py` | 青文官網 | 青文出版預定表與預購新書 |
| `spp_official.py` | 尖端官網 | 尖端即將上市與特裝預購 |
| `egmanga_official.py` | 長鴻官網 | 長鴻新刊月表與預告 |
| `tohan_official.py` | 台灣東販官網 | 台灣東販本月新刊與預購 |

## 外附同人站點爬蟲（`scrapers/doujin/`，v4.14.0+ 熱抽換）
除上述 11 個商業書店模組外，`scrapers/doujin/` 亦支援獨立外附與熱重載（改版免重包 `BookTracker.exe`）：
- `scrapers/doujin/melonbooks.py`：哈密瓜商品詳情、社團主頁、社團作品清單與無遮罩封面解析器。
- `scrapers/doujin/toranoana.py`：虎之穴（含 R18）商品詳情、社團主頁與作品解析器。

## 內建可供外部 `.py` 模組直接 `import` 的套件
主程式 `.exe` 已預先打包以下常用爬蟲套件，你的電腦**不需要安裝 Python** 即可在這些 `.py` 檔中使用：
- `requests`
- `bs4` (`BeautifulSoup`)
- `lxml`
- Python 標準函式庫（`re`, `json`, `datetime`, `urllib`, `html` 等）

## 新增自訂書店模組規範
在 `scrapers/` 中新增任意 `.py` 檔（例如 `sanmin.py`），只要定義以下內容即可被主程式自動偵測：

```python
STORE_ID = "sanmin"
STORE_NAME = "三民網路書店"
VERSION = "1.0.0"
DESCRIPTION = "三民漫畫與輕小說新書"

def fetch_new_books(categories=None, limit_per_category=60, config=None):
    return {
        "books": [
            {
                "title": "書名 (01)",
                "author": "作者",
                "publisher": "出版社",
                "publish_date": "2026-12-16",
                "list_price": 240,
                "sale_price": 190,
                "store": STORE_NAME,
                "url": "https://...",
                "image_url": "https://...",
                "category": "輕小說",
                "is_ebook": False,
                "note": "",
            }
        ],
        "warning": "",
    }
```
