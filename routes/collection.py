"""
👤 創作人共通樞紐（/api/persons/*）與 ✍️ 簽名收藏館（/api/signatures/*）路由（routes/collection.py，Stage 2 v5.0.0）。
- 嚴格遵守隱私實體隔離紅線 #7：
  - public_mode=1（🛡️ 公開展示模式）全面過濾 visibility=private 簽名、私密計數與私密照片
  - 切換 public ↔ private 自動於 collection_public/ ↔ collection_private/ 實體搬移實拍圖
  - 雲端同步分流：public → 公開保護分頁「簽名收藏」；private → 隱藏鎖定分頁「_簽名收藏_私密」
"""

from __future__ import annotations

from datetime import datetime
import json
import uuid
from typing import Any, Dict, List

from flask import Blueprint, current_app, jsonify, request

from core.config import load_config, save_config
from core.cover_vault import build_local_cover_index, get_local_cover_url_from_index
from core.db.repositories.collection_repo import (
    BUILTIN_ITEM_TYPES,
    BUILTIN_PERSON_ROLES,
    BUILTIN_SIGN_STYLES,
    CollectionRepository,
    extract_clean_creator_names,
    normalize_person_key,
)
from core.logger import get_action_logger
from core.media_vault import move_media_between_privacy_zones, save_media_image
from core.normalizer import normalize_isbn
from core.rollback_manager import get_rollback_manager
from core.rules.creators import DEFAULT_SPONSOR_BADGE_STYLE, SPONSOR_BADGE_STYLES
from core.rules.title import is_confirmed_signed_book

bp = Blueprint("bt_collection", __name__)


def _ctx() -> Dict[str, Any]:
    return current_app.config.get("BT_CTX") or {}


def _logger():
    return _ctx().get("logger") or get_action_logger()


def _storage():
    return _ctx().get("storage")


def _get_gas():
    fn = _ctx().get("get_gas")
    return fn() if callable(fn) else None


def _schedule_cloud_sync(reason: str = "") -> None:
    fn = _ctx().get("schedule_collection_sync")
    if callable(fn):
        try:
            fn(reason=reason)
        except Exception:
            pass


def _is_public_mode() -> bool:
    return str(request.args.get("public_mode") or "").strip().lower() in ("1", "true", "yes")


def _attach_linked_book_covers(signatures: List[Dict[str, Any]], sheet_state: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """v5.1.3：為帶有 linked_record_id 的簽名收藏附加關聯書籍封面網址（linked_book_cover_url），未補實拍前先以原書封面預覽。"""
    if not signatures or not isinstance(sheet_state, dict):
        return signatures
    need_rids = {
        str(s.get("linked_record_id") or "").strip()
        for s in signatures
        if str(s.get("linked_record_id") or "").strip()
    }
    if not need_rids:
        return signatures
    cloud_covs = sheet_state.get("cover_urls") if isinstance(sheet_state.get("cover_urls"), dict) else {}
    cover_idx = build_local_cover_index()
    rid_to_cover: Dict[str, str] = {}
    rid_to_title: Dict[str, str] = {}
    for sec in ("purchased", "wishlist", "ebook_wishlist"):
        for r in (sheet_state.get(sec) or []):
            if not isinstance(r, dict):
                continue
            rid = str(r.get("系統ID") or "").strip()
            if not rid or rid not in need_rids or rid in rid_to_cover:
                continue
            bk = str(r.get("辨識鍵") or "").strip()
            isbn = normalize_isbn(str(r.get("ISBN") or ""))
            title = str(r.get("書名") or "").strip()
            local_u = get_local_cover_url_from_index(cover_idx, isbn=isbn, book_key=bk, record_id=rid, title=title)
            cloud_u = str(cloud_covs.get(rid) or cloud_covs.get(isbn) or cloud_covs.get(bk) or "").strip()
            cov_u = local_u or cloud_u or str(r.get("_cover_url") or "").strip()
            if cov_u:
                rid_to_cover[rid] = cov_u
            if title:
                rid_to_title[rid] = title
    for s in signatures:
        rid = str(s.get("linked_record_id") or "").strip()
        if rid:
            s["linked_book_cover_url"] = rid_to_cover.get(rid, "")
            if rid in rid_to_title:
                s["linked_book_title"] = rid_to_title[rid]
        else:
            s.setdefault("linked_book_cover_url", "")
    return signatures


def _build_creator_works_wall(
    person: Dict[str, Any],
    sheet_state: Dict[str, Any],
    circles: List[Dict[str, Any]],
    signatures: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """圍繞單一創作人（含全部別名）彙整一站式三區展示牆：① 商業書籍、② 同人社團與作品、③ 簽名收藏。"""
    name_keys = {normalize_person_key(person.get("display_name"))} | {
        normalize_person_key(a) for a in (person.get("alias_names") or [])
    }
    name_keys.discard("")

    commercial_books: List[Dict[str, Any]] = []
    doujin_books: List[Dict[str, Any]] = []
    matched_circles: List[Dict[str, Any]] = []

    for c in (circles or []):
        if not isinstance(c, dict):
            continue
        c_keys = {normalize_person_key(a) for a in (c.get("authors") or [])}
        if c_keys & name_keys:
            matched_circles.append(c)
    matched_circle_keys = {normalize_person_key(c.get("circle_name")) for c in matched_circles}

    for sec, label in (("purchased", "已購買"), ("wishlist", "實體待購"), ("ebook_wishlist", "電子待購")):
        for r in (sheet_state.get(sec) or []):
            if not isinstance(r, dict):
                continue
            au_keys = {normalize_person_key(x) for x in extract_clean_creator_names(r.get("作者") or "")}
            ill_keys = {normalize_person_key(x) for x in extract_clean_creator_names(r.get("繪師") or "")}
            cir_k = normalize_person_key(r.get("社團") or "")
            hit_au = bool(au_keys & name_keys)
            hit_ill = bool(ill_keys & name_keys)
            hit_cir = bool(cir_k and cir_k in matched_circle_keys)
            if not (hit_au or hit_ill or hit_cir):
                continue
            item = {
                "record_id": str(r.get("系統ID") or ""),
                "sheet_label": label,
                "title": str(r.get("書名") or ""),
                "publisher": str(r.get("出版社") or ""),
                "circle": str(r.get("社團") or ""),
                "author": str(r.get("作者") or ""),
                "illustrator": str(r.get("繪師") or ""),
                "media_type": str(r.get("載體類型") or ""),
                "signed_book": is_confirmed_signed_book(r),
                "matched_as": "繪師" if hit_ill else ("社團" if hit_cir else "作者"),
            }
            if str(r.get("社團") or "").strip():
                doujin_books.append(item)
            else:
                commercial_books.append(item)

    pid = str(person.get("person_id") or "")
    matched_sigs = []
    for s in (signatures or []):
        signers = s.get("signers") or []
        hit_sig = any(
            (str(sn.get("person_id") or "") == pid)
            or (normalize_person_key(sn.get("signer_name")) in name_keys)
            for sn in signers
        )
        if hit_sig:
            matched_sigs.append(s)

    return {
        "person": person,
        "commercial_books": commercial_books,
        "commercial_count": len(commercial_books),
        "doujin_circles": matched_circles,
        "doujin_books": doujin_books,
        "doujin_count": len(doujin_books),
        "signatures": matched_sigs,
        "signature_count": len(matched_sigs),
    }


# ==================== 👤 創作人共通樞紐 API ====================

@bp.route("/api/persons", methods=["GET"])
def api_list_persons():
    repo = CollectionRepository()
    pub_mode = _is_public_mode()
    q = request.args.get("q", "")
    role = request.args.get("role", "")
    persons = repo.list_persons(query=q, role=role)
    sigs = repo.list_signatures(public_only=pub_mode)
    st = _storage()
    state = (st.get_kv("sheet_state") if st else None) or {}
    cfg = load_config() or {}
    circles = list(cfg.get("doujin_circles") or [])
    repo.attach_work_counts_to_persons(persons, state, circles, sigs, public_mode=pub_mode)
    ignored = repo.list_ignored_persons()
    fav_groups = repo.list_favorite_groups()
    ui_prefs = cfg.get("ui_prefs") if isinstance(cfg.get("ui_prefs"), dict) else {}
    sup_style = str(ui_prefs.get("sponsor_badge_style") or DEFAULT_SPONSOR_BADGE_STYLE).strip().lower()
    valid_styles = {s["key"] for s in SPONSOR_BADGE_STYLES}
    if sup_style not in valid_styles:
        sup_style = DEFAULT_SPONSOR_BADGE_STYLE

    return jsonify({
        "ok": True,
        "persons": persons,
        "count": len(persons),
        "ignored_count": len(ignored),
        "favorite_groups": fav_groups,
        "sponsor_badge_style": sup_style,
        "builtin_roles": list(BUILTIN_PERSON_ROLES),
        "public_mode": pub_mode,
    })


@bp.route("/api/persons/<person_id>/flags", methods=["POST"])
def api_set_person_flags(person_id: str):
    """快速切換創作人之「❤️ 我的最愛／分群」與「✦ 贊助中／多平台」標記。"""
    data = request.get_json(silent=True) or {}
    repo = CollectionRepository()
    updated = repo.set_person_flags(
        person_id,
        is_favorite=data.get("is_favorite") if "is_favorite" in data else None,
        favorite_group=data.get("favorite_group") if "favorite_group" in data else None,
        is_supporting=data.get("is_supporting") if "is_supporting" in data else None,
        support_platforms=data.get("support_platforms") if "support_platforms" in data else None,
    )
    if not updated:
        return jsonify({"ok": False, "error": f"找不到創作人：{person_id}"}), 404
    _logger().info(
        "COLLECTION",
        "collection.person.flags",
        f"已更新創作人標記：{updated['display_name']}（最愛={updated['is_favorite']}、贊助中={updated['is_supporting']}）",
    )
    _schedule_cloud_sync("person_flags")
    return jsonify({"ok": True, "person": updated, "favorite_groups": repo.list_favorite_groups()})


@bp.route("/api/persons/<person_id>/media", methods=["POST"])
def api_upload_person_media(person_id: str):
    """上傳創作人專屬頭像（avatar）或背景橫幅（banner）至統一素材庫 data/media/creators/。"""
    repo = CollectionRepository()
    person = repo.get_person(person_id)
    if not person:
        return jsonify({"ok": False, "error": f"找不到創作人：{person_id}"}), 404
    slot = str(request.form.get("slot") or "avatar").strip().lower()
    if slot not in ("avatar", "banner"):
        return jsonify({"ok": False, "error": "slot 僅支援 avatar 或 banner"}), 400
    f = request.files.get("file")
    if not f:
        return jsonify({"ok": False, "error": "缺少上傳圖片 file"}), 400
    raw = f.read()
    if not raw or len(raw) > 20 * 1024 * 1024:
        return jsonify({"ok": False, "error": "圖片檔案為空或超過 20 MB 上限"}), 400
    try:
        max_w = 512 if slot == "avatar" else 1280
        pref = f"{person_id}_{slot}_{uuid.uuid4().hex[:6]}"
        saved_m = save_media_image("creators", raw, preferred_key=pref, max_width=max_w)
        field = "avatar_media" if slot == "avatar" else "banner_media"
        upd = dict(person)
        upd[field] = saved_m["media_key"]
        saved_p = repo.upsert_person(upd)
        _logger().success("COLLECTION", "collection.person.media", f"已上傳創作人{slot}圖：{person['display_name']}（{saved_m['media_key']}）")
        _schedule_cloud_sync("person_media")
        return jsonify({"ok": True, "media_key": saved_m["media_key"], "url": saved_m["url"], "person": saved_p})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@bp.route("/api/persons/sync_favorites_vip", methods=["POST"])
def api_sync_favorites_to_vip():
    """一鍵將「❤️ 我的最愛」創作者同步加入每日新書 VIP 特別關注名單（不覆蓋既有 VIP，自動備份雲端設定）。"""
    repo = CollectionRepository()
    favs = [p for p in repo.list_persons() if p.get("is_favorite")]
    cfg = load_config() or {}
    vip = dict(cfg.get("vip_watch") or {})
    cur_authors = list(vip.get("authors") or [])
    cur_ills = list(vip.get("illustrators") or [])
    seen_a = {str(x).strip().lower() for x in cur_authors if str(x).strip()}
    seen_i = {str(x).strip().lower() for x in cur_ills if str(x).strip()}
    added_a = 0
    added_i = 0
    for p in favs:
        nm = str(p.get("display_name") or "").strip()
        if not nm:
            continue
        nk = nm.lower()
        roles = set(p.get("roles") or [])
        if "繪師" in roles or "插畫家" in roles:
            if nk not in seen_i:
                cur_ills.append(nm)
                seen_i.add(nk)
                added_i += 1
        if nk not in seen_a:
            cur_authors.append(nm)
            seen_a.add(nk)
            added_a += 1
    vip["authors"] = cur_authors
    vip["illustrators"] = cur_ills
    save_config({"vip_watch": vip})
    se = _ctx().get("sync_engine")
    if se is not None:
        se.enqueue_settings_backup(reason="sync_favorites_vip", delay_sec=4.0)
    _logger().success(
        "COLLECTION",
        "collection.person.sync_vip",
        f"已將 {len(favs)} 位最愛創作者同步至每日新書 VIP 關注（新增作者 +{added_a}、繪師 +{added_i}）",
    )
    return jsonify({
        "ok": True,
        "favorite_count": len(favs),
        "added_authors": added_a,
        "added_illustrators": added_i,
    })


@bp.route("/api/persons/sponsor_badge_style", methods=["POST"])
def api_set_sponsor_badge_style():
    """切換並同步「贊助中」徽章風格（royal 冰藍星鑽／violet 皇冠紫粉／emerald 翠綠徽盾），同步至雲端設定供手機端跟隨。"""
    data = request.get_json(silent=True) or {}
    style = str(data.get("style") or DEFAULT_SPONSOR_BADGE_STYLE).strip().lower()
    valid = {s["key"] for s in SPONSOR_BADGE_STYLES}
    if style not in valid:
        return jsonify({"ok": False, "error": f"不支援的贊助徽章風格：{style}"}), 400
    save_config({"ui_prefs": {"sponsor_badge_style": style}})
    se = _ctx().get("sync_engine")
    if se is not None:
        se.enqueue_settings_backup(reason="sponsor_badge_style", delay_sec=4.0)
    _logger().info("COLLECTION", "collection.sponsor_badge.style", f"已切換贊助中徽章風格為：{style}")
    return jsonify({"ok": True, "sponsor_badge_style": style})


@bp.route("/api/persons", methods=["POST"])
def api_upsert_person():
    data = request.get_json(silent=True) or {}
    try:
        saved = CollectionRepository().upsert_person(data)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    _logger().success("COLLECTION", "collection.person.save", f"已儲存創作人主檔：{saved['display_name']}")
    _schedule_cloud_sync("person_save")
    return jsonify({"ok": True, "person": saved})


@bp.route("/api/persons/<person_id>", methods=["GET"])
def api_get_person_wall(person_id: str):
    """一站式創作人三區展示牆（商業書 ＋ 同人社團／作品 ＋ 簽名收藏，支援 public_mode=1 隱私隔離）。"""
    repo = CollectionRepository()
    person = repo.get_person(person_id)
    if not person:
        return jsonify({"ok": False, "error": f"找不到創作人：{person_id}"}), 404
    pub_mode = _is_public_mode()
    st = _storage()
    state = (st.get_kv("sheet_state") if st else None) or {}
    circles = list((load_config() or {}).get("doujin_circles") or [])
    sigs = _attach_linked_book_covers(repo.list_signatures(public_only=pub_mode), state)
    wall = _build_creator_works_wall(person, state, circles, sigs)
    return jsonify({"ok": True, "public_mode": pub_mode, **wall})


@bp.route("/api/persons/<person_id>", methods=["DELETE"])
def api_delete_person(person_id: str):
    repo = CollectionRepository()
    existing = repo.get_person(person_id)
    if not existing:
        return jsonify({"ok": False, "error": f"找不到創作人：{person_id}"}), 404
    ignore_flag = str(request.args.get("ignore") or "").strip().lower() in ("1", "true", "yes")
    repo.delete_person(person_id)
    ignored_names: List[str] = []
    if ignore_flag:
        repo.ignore_person_name(existing["display_name"], reason="使用者手動移除並排除自動匯入")
        ignored_names.append(existing["display_name"])
    _logger().info(
        "COLLECTION",
        "collection.person.delete",
        f"已刪除創作人主檔：{existing['display_name']}" + ("（並加入自動匯入排除名單）" if ignore_flag else ""),
    )
    _schedule_cloud_sync("person_delete_ignore" if ignore_flag else "person_delete")
    if ignore_flag:
        se = _ctx().get("sync_engine")
        if se is not None:
            se.enqueue_settings_backup(reason="person_delete_ignore", delay_sec=5.0)
    return jsonify({"ok": True, "deleted_id": person_id, "ignored": ignore_flag, "ignored_names": ignored_names})


@bp.route("/api/persons/by_name", methods=["GET"])
def api_get_person_wall_by_name():
    """依創作者名稱（或別名）直接查詢並回傳一站式三區展示牆；若尚未建檔則回傳虛擬展示牆供檢視與一鍵建檔。"""
    raw_name = str(request.args.get("name") or "").strip()
    if not raw_name:
        return jsonify({"ok": False, "error": "缺少創作者名稱 name"}), 400
    repo = CollectionRepository()
    pub_mode = _is_public_mode()
    matches = repo.find_persons_by_name(raw_name)
    is_virtual = False
    if matches:
        person = matches[0]
    else:
        is_virtual = True
        person = {
            "person_id": "",
            "display_name": raw_name,
            "roles": [],
            "aliases": [],
            "alias_names": [],
            "affiliation": "",
            "links": {},
            "note": "",
        }
    st = _storage()
    state = (st.get_kv("sheet_state") if st else None) or {}
    circles = list((load_config() or {}).get("doujin_circles") or [])
    sigs = _attach_linked_book_covers(repo.list_signatures(public_only=pub_mode), state)
    wall = _build_creator_works_wall(person, state, circles, sigs)
    return jsonify({"ok": True, "public_mode": pub_mode, "is_virtual": is_virtual, **wall})


@bp.route("/api/persons/sync_from_library", methods=["POST"])
def api_sync_persons_from_library():
    """一鍵依正規化名字將全書庫（作者／繪師／同人社團）增量整合匯入創作人共通樞紐（跳過排除名單）。"""
    st = _storage()
    state = (st.get_kv("sheet_state") if st else None) or {}
    circles = list((load_config() or {}).get("doujin_circles") or [])
    res = CollectionRepository().auto_sync_persons_from_library(state, circles)
    _logger().success(
        "COLLECTION",
        "collection.person.sync_library",
        f"已完成全書庫創作人匯入整合：新增 {res['created']} 位、補齊 {res['updated']} 位、略過排除名單 {res['skipped_ignored']} 項（共 {res['total_persons']} 位）",
    )
    if res.get("created") or res.get("updated"):
        _schedule_cloud_sync("person_sync_library")
    return jsonify(res)


@bp.route("/api/persons/external_ids", methods=["GET", "POST"])
def api_person_external_ids():
    """查詢或綁定繪師／創作人外部站點 ID（獨立資料表 person_external_ids，同步備份至雲端 _人物外部ID）。"""
    repo = CollectionRepository()
    if request.method == "GET":
        pid = str(request.args.get("person_id") or "").strip()
        items = repo.list_person_external_ids(person_id=pid)
        return jsonify({"ok": True, "external_ids": items, "count": len(items)})
    data = request.get_json(silent=True) or {}
    items_in = data.get("items") if isinstance(data.get("items"), list) else [data]
    saved_list = []
    for it in items_in:
        if not isinstance(it, dict):
            continue
        try:
            row = repo.upsert_person_external_id(
                person_id=str(it.get("person_id") or ""),
                artist_name=str(it.get("artist_name") or it.get("display_label") or ""),
                platform=str(it.get("platform") or ""),
                external_id=str(it.get("external_id") or ""),
                profile_url=str(it.get("profile_url") or ""),
                display_label=str(it.get("display_label") or it.get("artist_name") or ""),
                auto_create_person=bool(it.get("auto_create_person", False)),
            )
            saved_list.append(row)
        except ValueError as exc:
            if len(items_in) == 1:
                return jsonify({"ok": False, "error": str(exc)}), 400
    if saved_list:
        _logger().info(
            "COLLECTION",
            "collection.person.ext_id_save",
            f"已綁定 {len(saved_list)} 筆創作人外部站點 ID",
        )
        _schedule_cloud_sync("person_ext_id")
    return jsonify({"ok": True, "saved": saved_list, "count": len(saved_list)})


@bp.route("/api/persons/external_ids/<int:ext_id>", methods=["DELETE"])
def api_delete_person_external_id(ext_id: int):
    ok = CollectionRepository().delete_person_external_id(ext_id)
    if ok:
        _schedule_cloud_sync("person_ext_id_delete")
    return jsonify({"ok": True, "deleted": ok, "id": ext_id})


@bp.route("/api/persons/ignored", methods=["GET"])
def api_list_ignored_persons():
    items = CollectionRepository().list_ignored_persons()
    return jsonify({"ok": True, "ignored": items, "count": len(items)})


@bp.route("/api/persons/ignored", methods=["POST"])
def api_add_ignored_person():
    data = request.get_json(silent=True) or {}
    try:
        res = CollectionRepository().ignore_person_name(
            str(data.get("name") or ""),
            reason=str(data.get("reason") or "非創作者或手動排除"),
        )
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    _logger().info("COLLECTION", "collection.person.ignore", f"已加入自動匯入排除名單：{res['name']}")
    _schedule_cloud_sync("person_ignore")
    se = _ctx().get("sync_engine")
    if se is not None:
        se.enqueue_settings_backup(reason="person_ignore", delay_sec=5.0)
    return jsonify(res)


@bp.route("/api/persons/ignored/<name_key>", methods=["DELETE"])
def api_remove_ignored_person(name_key: str):
    ok = CollectionRepository().unignore_person_name(name_key)
    if ok:
        _logger().info("COLLECTION", "collection.person.unignore", f"已自排除名單還原：{name_key}")
        _schedule_cloud_sync("person_unignore")
        se = _ctx().get("sync_engine")
        if se is not None:
            se.enqueue_settings_backup(reason="person_unignore", delay_sec=5.0)
    return jsonify({"ok": True, "removed": ok, "name_key": name_key})


@bp.route("/api/persons/merge", methods=["POST"])
def api_merge_persons():
    data = request.get_json(silent=True) or {}
    try:
        res = CollectionRepository().merge_persons(
            str(data.get("keep_person_id") or ""),
            str(data.get("absorb_person_id") or ""),
        )
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    _logger().success(
        "COLLECTION",
        "collection.person.merge",
        f"已合併創作人主檔 → {res['merged_person']['display_name']}（吸收 {res['absorbed_person_id']}）",
    )
    _schedule_cloud_sync("person_merge")
    return jsonify(res)


@bp.route("/api/persons/split", methods=["POST"])
def api_split_person_alias():
    data = request.get_json(silent=True) or {}
    try:
        res = CollectionRepository().split_alias_to_new_person(
            str(data.get("person_id") or ""),
            str(data.get("alias_name") or ""),
            new_display_name=str(data.get("new_display_name") or ""),
            roles=data.get("roles"),
        )
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    _logger().success(
        "COLLECTION",
        "collection.person.split",
        f"已將別名拆分為獨立創作人：{res['new_person']['display_name']}",
    )
    _schedule_cloud_sync("person_split")
    return jsonify(res)


@bp.route("/api/persons/suggest_drafts", methods=["GET"])
def api_suggest_person_drafts():
    """從書單與同人社團產出完整「尚未建檔創作人」初稿清單（不設 100 筆截斷上限，並過濾排除名單）。"""
    st = _storage()
    state = (st.get_kv("sheet_state") if st else None) or {}
    circles = list((load_config() or {}).get("doujin_circles") or [])
    limit_val = int(request.args.get("limit") or 0)
    drafts = CollectionRepository().suggest_person_drafts(state, circles, limit=limit_val)
    return jsonify({"ok": True, "drafts": drafts, "count": len(drafts)})


# ==================== ✍️ 簽名收藏館 API ====================

@bp.route("/api/signatures", methods=["GET"])
def api_list_signatures():
    pub_mode = _is_public_mode()
    repo = CollectionRepository()
    items = repo.list_signatures(
        public_only=pub_mode,
        visibility=request.args.get("visibility", ""),
        role=request.args.get("role", ""),
        item_type=request.args.get("item_type", ""),
        query=request.args.get("q", ""),
        person_id=request.args.get("person_id", ""),
    )
    st = _storage()
    state = (st.get_kv("sheet_state") if st else None) or {}
    _attach_linked_book_covers(items, state)
    all_all = repo.list_signatures(public_only=False)
    pub_cnt = sum(1 for x in all_all if x.get("visibility") == "public")
    priv_cnt = 0 if pub_mode else sum(1 for x in all_all if x.get("visibility") == "private")
    return jsonify({
        "ok": True,
        "signatures": items,
        "count": len(items),
        "public_count": pub_cnt,
        "private_count": priv_cnt,
        "public_mode": pub_mode,
        "builtin_roles": list(BUILTIN_PERSON_ROLES),
        "builtin_item_types": list(BUILTIN_ITEM_TYPES),
        "builtin_sign_styles": list(BUILTIN_SIGN_STYLES),
    })


@bp.route("/api/signatures", methods=["POST"])
def api_upsert_signature():
    data = request.get_json(silent=True) or {}
    repo = CollectionRepository()
    try:
        saved, prev_vis = repo.upsert_signature(data)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400

    # 切換 🌐 可公開 ↔ 🔒 不可公開時，同步在 collection_public/ ↔ collection_private/ 實體搬移實拍圖！
    new_vis = str(saved.get("visibility") or "public")
    moved_media = 0
    if prev_vis and prev_vis != new_vis:
        from_z = "collection_public" if prev_vis == "public" else "collection_private"
        to_z = "collection_public" if new_vis == "public" else "collection_private"
        for mk in (saved.get("media_keys") or []):
            try:
                m_res = move_media_between_privacy_zones(mk, from_zone=from_z, to_zone=to_z)
                if m_res.get("moved"):
                    moved_media += 1
            except Exception:
                pass

    vis_lbl = "🌐 可公開" if new_vis == "public" else "🔒 不可公開"
    _logger().success(
        "COLLECTION",
        "collection.signature.save",
        f"已儲存簽名收藏「{saved['item_title']}」（{vis_lbl}" + (f"・同步搬移 {moved_media} 張實拍圖" if moved_media else "") + "）",
    )
    _schedule_cloud_sync("signature_save")
    return jsonify({"ok": True, "signature": saved, "moved_media": moved_media})


@bp.route("/api/signatures/<signature_id>", methods=["DELETE"])
def api_delete_signature(signature_id: str):
    repo = CollectionRepository()
    deleted = repo.delete_signature(signature_id)
    if not deleted:
        return jsonify({"ok": False, "error": f"找不到簽名收藏：{signature_id}"}), 404
    # 留存統一本機可逆還原快照（RollbackManager -> undo_snapshots）
    undo_id = f"undo_sig_{uuid.uuid4().hex[:8]}"
    get_rollback_manager().record(
        undo_id=undo_id,
        op_type="signature",
        module="COLLECTION",
        label=f"✍️ 刪除簽名收藏：{deleted.get('item_title', '')}",
        summary=f"visibility={deleted.get('visibility')}",
        payload={"signature": deleted, "deleted_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "count": 1},
    )
    _logger().info("COLLECTION", "collection.signature.delete", f"已刪除簽名收藏：{deleted.get('item_title', '')}")
    _schedule_cloud_sync("signature_delete")
    return jsonify({"ok": True, "deleted_id": signature_id, "undo_id": undo_id})


@bp.route("/api/signatures/convert_from_books", methods=["POST"])
def api_convert_signed_books():
    """一鍵將既有書庫中標記「簽名書=是」之書籍轉換連動至簽名收藏館。"""
    st = _storage()
    state = (st.get_kv("sheet_state") if st else None) or {}
    res = CollectionRepository().convert_signed_books_to_signatures(state)
    _logger().success(
        "COLLECTION",
        "collection.signature.convert_books",
        f"已從既有簽名書轉換建立 {res['created']} 筆簽名收藏（略過已連動 {res['skipped']} 筆）",
    )
    if res.get("created"):
        _schedule_cloud_sync("signature_convert")
    return jsonify({"ok": True, **res})


def _sig_to_sheet_row(sig: Dict[str, Any]) -> Dict[str, Any]:
    signers = sig.get("signers") or []
    names = " / ".join(str(x.get("signer_name") or "") for x in signers if x.get("signer_name"))
    roles = " / ".join(dict.fromkeys(str(x.get("role_at_event") or "") for x in signers if x.get("role_at_event")))
    ded = str(sig.get("dedication_text") or "") if sig.get("has_dedication") else ""
    return {
        "簽名ID": str(sig.get("signature_id") or ""),
        "簽名物品": str(sig.get("item_title") or ""),
        "物品類型": str(sig.get("item_type") or ""),
        "簽名者": names,
        "身分": roles,
        "簽名形式": str(sig.get("sign_style") or ""),
        "上款": ded,
        "取得管道": str(sig.get("acquire_method") or ""),
        "活動名稱": str(sig.get("event_name") or ""),
        "取得日期": str(sig.get("acquired_at") or ""),
        "保存位置": str(sig.get("location") or ""),
        "品況": str(sig.get("condition") or ""),
        "關聯書籍ID": str(sig.get("linked_record_id") or ""),
        "購入價": sig.get("purchase_price") or 0,
        "估值": sig.get("estimated_value") or 0,
        "備註": str(sig.get("note") or ""),
    }


def _person_to_sheet_row(p: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "person_id": str(p.get("person_id") or ""),
        "display_name": str(p.get("display_name") or ""),
        "roles_json": json.dumps(p.get("roles") or [], ensure_ascii=False),
        "aliases_json": json.dumps(p.get("alias_names") or [], ensure_ascii=False),
        "affiliation": str(p.get("affiliation") or ""),
        "links_json": json.dumps(p.get("links") or {}, ensure_ascii=False),
        "note": str(p.get("note") or ""),
        "is_favorite": 1 if p.get("is_favorite") else 0,
        "favorite_group": str(p.get("favorite_group") or ""),
        "is_supporting": 1 if p.get("is_supporting") else 0,
        "support_platforms_json": json.dumps(p.get("support_platforms") or [], ensure_ascii=False),
        "avatar_media": str(p.get("avatar_media") or ""),
        "banner_media": str(p.get("banner_media") or ""),
        "updated_at": str(p.get("updated_at") or ""),
    }


def _ext_id_to_sheet_row(e: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "person_id": str(e.get("person_id") or ""),
        "platform": str(e.get("platform") or ""),
        "external_id": str(e.get("external_id") or ""),
        "profile_url": str(e.get("profile_url") or ""),
        "display_label": str(e.get("display_label") or ""),
        "updated_at": str(e.get("updated_at") or ""),
    }


ALL_COLLECTION_CLOUD_TABLES = (
    "signatures_public",
    "signatures_private",
    "persons",
    "person_external_ids",
)

_REASON_TO_COLLECTION_TABLES = {
    "person_ext_id": ("person_external_ids",),
    "person_ext_id_delete": ("person_external_ids",),
    "person_save": ("persons", "person_external_ids"),
    "person_flags": ("persons",),
    "person_media": ("persons",),
    "person_delete": ("persons", "person_external_ids"),
    "person_delete_ignore": ("persons", "person_external_ids", "decisions"),
    "person_ignore": ("decisions",),
    "person_unignore": ("decisions",),
    "person_sync_library": ("persons", "person_external_ids"),
    "person_merge": ("persons", "person_external_ids"),
    "person_split": ("persons", "person_external_ids"),
    "signature_save": ("signatures_public", "signatures_private"),
    "signature_delete": ("signatures_public", "signatures_private"),
    "signature_convert": ("signatures_public", "signatures_private", "persons"),
    "signature_book_sync": ("signatures_public", "signatures_private"),
}


def resolve_collection_tables_for_reason(reason: str = "") -> tuple:
    """依異動原因精準決定需要同步的雲端分頁，避免刪 1 筆創作人卻重推全部 4 張表。"""
    key = str(reason or "").strip().lower()
    return _REASON_TO_COLLECTION_TABLES.get(key, ALL_COLLECTION_CLOUD_TABLES)


def build_collection_table_rows(table_name: str, repo: Optional[CollectionRepository] = None) -> List[Dict[str, Any]]:
    """依標準分頁名從 SQLite 現場組裝最新雲端列（供 CloudWriteGateway P3 通道推播時讀取最新狀態）。"""
    r = repo or CollectionRepository()
    t = str(table_name or "").strip()
    if t == "signatures_public":
        return [_sig_to_sheet_row(s) for s in r.list_signatures(public_only=False, visibility="public")]
    if t == "signatures_private":
        return [_sig_to_sheet_row(s) for s in r.list_signatures(public_only=False, visibility="private")]
    if t == "persons":
        return [_person_to_sheet_row(p) for p in r.list_persons()]
    if t == "person_external_ids":
        return [_ext_id_to_sheet_row(e) for e in r.list_person_external_ids()]
    return []


def sync_all_collection_tables_to_cloud(
    sync_engine: Any,
    logger: Any = None,
    *,
    tables: Optional[List[str] | tuple] = None,
    reason: str = "manual",
    flush_now: bool = True,
    delay_sec: float = 8.0,
) -> Dict[str, Any]:
    """
    v5.0.8：統一經由 CloudWriteGateway（P3 hidden_table 通道）同步創作人與簽名雲端分頁：
    - 嚴禁繞道直呼底層 GasClient 寫入方法，確保與主書單排隊不搶鎖、同表折疊最新快照、失敗自動退避重試！
    - 公開簽名 → 公開鎖定「簽名收藏」
    - 私密簽名 → 隱藏鎖定「_簽名收藏_私密」
    - 創作人主檔 → 公開鎖定「創作人主檔」（自動遷移舊隱藏 _人物主檔）
    - 繪師／創作人外部站點 ID → 隱藏鎖定「_人物外部ID」
    """
    repo = CollectionRepository()
    target_tables = tuple(tables) if tables else ALL_COLLECTION_CLOUD_TABLES
    counts = {
        "signatures_public": len(repo.list_signatures(public_only=False, visibility="public")),
        "signatures_private": len(repo.list_signatures(public_only=False, visibility="private")),
        "persons": len(repo.list_persons()),
        "person_external_ids": len(repo.list_person_external_ids()),
    }

    for tname in target_tables:
        sync_engine.enqueue_hidden_table(
            tname,
            reason=reason,
            delay_sec=(30.0 if flush_now else delay_sec),
            immediate=False,
        )

    if flush_now:
        ok, err = sync_engine.flush_channel_now("hidden_table", wait_timeout=15.0)
        if not ok:
            raise RuntimeError(err or "雲端寫入閘道同步收藏分頁失敗")
        if logger is not None:
            logger.success(
                "COLLECTION",
                "collection.sync_cloud.done",
                f"已完成雲端分流同步（經寫入閘道）：創作人 {counts['persons']} 位（創作人主檔）、外部 ID {counts['person_external_ids']} 筆（_人物外部ID）、公開簽名 {counts['signatures_public']} 筆（簽名收藏）、私密簽名 {counts['signatures_private']} 筆（_簽名收藏_私密）",
            )

    return {
        "ok": True,
        "queued": not flush_now,
        "tables": list(target_tables),
        "public_synced": counts["signatures_public"] if "signatures_public" in target_tables else 0,
        "private_synced": counts["signatures_private"] if "signatures_private" in target_tables else 0,
        "persons_synced": counts["persons"] if "persons" in target_tables else 0,
        "external_ids_synced": counts["person_external_ids"] if "person_external_ids" in target_tables else 0,
    }


@bp.route("/api/signatures/sync_cloud", methods=["POST"])
def api_sync_collection_to_cloud():
    """將創作人總表、外部 ID 表與公開／私密簽名經由統一 CloudWriteGateway 分流同步至 Google 試算表。"""
    gas = _get_gas()
    if gas is None or not gas.is_configured():
        return jsonify({"ok": False, "error": "尚未設定 Google Apps Script 網址"}), 400
    sync_engine = _ctx().get("sync_engine")
    if sync_engine is None:
        return jsonify({"ok": False, "error": "雲端寫入閘道尚未就緒"}), 500
    try:
        res = sync_all_collection_tables_to_cloud(sync_engine, logger=_logger(), reason="manual", flush_now=True)
    except Exception as exc:
        _logger().error("COLLECTION", "collection.sync_cloud.fail", f"創作人與簽名分流同步試算表失敗：{exc}")
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify(res)
