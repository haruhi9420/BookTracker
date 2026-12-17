# 外附書店爬蟲模組說明（`scrapers/`）

此資料夾內的所有 `.py` 檔案（非 `_` 開頭）會在執行 `BookTracker.exe` 時**動態載入**。
當某一家網路書店改版時，你**不需要重新打包 `.exe`**，只需要用記事本或任意編輯器修改對應的 `.py` 檔案，然後在程式介面按下「重新載入模組」或重新抓取即可立即生效！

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
