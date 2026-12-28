"""Milestone 0-B 外附同人爬蟲模組（scrapers/doujin/）解析與動態載入測試。"""

from __future__ import annotations

import app as app_mod
import core.config as cfg_mod
import core.logger as log_mod
import core.paths as paths_mod
from core.scraper_loader import get_doujin_scraper, load_doujin_scrapers


def test_load_doujin_scrapers_discovers_melon_and_tora():
    loaded = load_doujin_scrapers(force_reload=True)
    ids = {s.store_id for s in loaded if s.module is not None}
    assert "melonbooks" in ids
    assert "toranoana" in ids
    assert get_doujin_scraper("melonbooks") is not None
    assert get_doujin_scraper("toranoana") is not None


def test_melonbooks_scraper_parse_detail_and_circle_profile():
    scraper = get_doujin_scraper("melonbooks")
    assert scraper is not None

    doujin_html = """
    <html><body>
      <div class="item-img">
        <figure><img src="https://melonbooks.akamaized.net/user_data/packages/resize_image.php?image=212001000001.jpg&c=1&aa=1" /></figure>
      </div>
      <table>
        <tr><th>サークル名</th><td><a href="/circle/index.php?circle_id=90012">測試同人社 (作品数:15)</a></td></tr>
        <tr><th>作家名</th><td><a href="/search/search.php?text_type=author&name=A">測試繪師 (テスト)</a></td></tr>
        <tr><th>発行日</th><td>2026/08/16</td></tr>
      </table>
    </body></html>
    """
    res = scraper.parse_detail_html(doujin_html, product_id="212001000001")
    assert res["is_commercial"] is False
    assert res["circle_name"] == "測試同人社"
    assert res["melon_circle_id"] == "90012"
    assert res["authors"] == ["測試繪師"]
    assert res["release_date"] == "2026-08-16"
    assert "c=1" not in res["cover_url"]
    assert "212001000001.jpg" in res["cover_url"]

    commercial_html = """
    <html><body>
      <table>
        <tr><th>出版社</th><td><a href="/search/search.php?maker_id=10">範例出版社</a></td></tr>
        <tr><th>レーベル</th><td>GA文庫</td></tr>
        <tr><th>作家名</th><td>原作：範例作者</td></tr>
      </table>
    </body></html>
    """
    res_c = scraper.parse_detail_html(commercial_html, product_id="999001")
    assert res_c["is_commercial"] is True
    assert res_c["circle_name"] == ""
    assert res_c["publisher"] == "範例出版社"
    assert res_c["authors"] == ["範例作者"]

    profile_html = """
    <html><body>
      <table>
        <tr><th>ペンネーム</th><td>測試繪師 (テストエシ)</td></tr>
        <tr><th>ホームページ</th><td><a href="https://www.pixiv.net/users/12345">Pixiv</a> <a href="https://x.com/demo_artist">X</a></td></tr>
      </table>
      <ul>
        <li>
          <a href="/detail/detail.php?product_id=1001" class="item-name">範例畫集 Vol.1</a>
          <img data-src="https://melonbooks.akamaized.net/user_data/packages/resize_image.php?image=1001.jpg&c=1" />
        </li>
      </ul>
    </body></html>
    """
    prof = scraper.parse_circle_profile(profile_html, circle_id="90012")
    assert prof["melon_circle_id"] == "90012"
    assert prof["authors"] == ["測試繪師"]
    assert "pixiv.net/users/12345" in prof["pixiv_url"]
    assert "x.com/demo_artist" in prof["twitter_url"]

    works = scraper.parse_circle_works(profile_html)
    assert len(works) == 1
    assert works[0]["product_id"] == "1001"
    assert "c=1" not in works[0]["cover_url"]


def test_toranoana_scraper_parse_detail_and_api(tmp_path, monkeypatch):
    scraper = get_doujin_scraper("toranoana")
    assert scraper is not None

    tora_html = """
    <html><body>
      <div class="product-detail-image"><img src="https://ecdnimg.toranoana.jp/ec/img/04/0031/demo_01.jpg" /></div>
      <table>
        <tr><th>サークル</th><td><a href="/cot/circle/556677/">海風工坊（5作品）</a></td></tr>
        <tr><th>作家</th><td><a href="/cot/author/1">海風畫師</a></td></tr>
        <tr><th>発行日</th><td>2026年12月30日</td></tr>
      </table>
    </body></html>
    """
    res = scraper.parse_detail_html(tora_html, product_id="040031000001")
    assert res["is_commercial"] is False
    assert res["circle_name"] == "海風工坊"
    assert res["tora_circle_id"] == "556677"
    assert res["authors"] == ["海風畫師"]
    assert res["release_date"] == "2026-12-30"
    assert "ecdnimg.toranoana.jp" in res["cover_url"]

    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(log_mod, "_GLOBAL_LOGGER", log_mod.ActionLogger(logs_dir=tmp_path / "logs"))

    client = app_mod.create_app().test_client()
    r = client.get("/api/scrapers/doujin").get_json()
    assert r["ok"] is True
    assert {s["store_id"] for s in r["scrapers"]} >= {"melonbooks", "toranoana"}
