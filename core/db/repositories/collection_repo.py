"""
👤 創作人共通樞紐（persons / person_aliases）與 ✍️ 簽名收藏（signatures / signature_signers）資料存取層（v5.0.0）。
- 內建 10 大創作人身分（支援自訂新增）
- 支援多重筆名／同人名／外文名（person_aliases）、合併同人（merge_persons）與拆分同名不同人（split_alias_to_new_person）
- 嚴格「只建議、不自動合併」初稿偵測（suggest_person_drafts）
- 簽名收藏完整支援多人聯簽、🌐 可公開 / 🔒 不可公開隱私分流、公開展示模式強制隔離與既有簽名書一鍵轉換連動
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
import json
import re
import unicodedata
import uuid
from typing import Any, Dict, List, Optional, Tuple

from core.db.connection import db_transaction, get_db_path
from core.db.memory_index import get_memory_index
from core.db.migrations import ensure_db_migrated

BUILTIN_PERSON_ROLES: Tuple[str, ...] = (
    "作者",
    "漫畫家",
    "繪師",
    "聲優",
    "作畫監督",
    "作曲者",
    "歌手",
    "偶像明星",
    "Vtuber",
    "Youtuber",
)

BUILTIN_ITEM_TYPES: Tuple[str, ...] = (
    "書籍",
    "色紙",
    "海報",
    "拍立得",
    "簽名照",
    "CD・唱片",
    "周邊",
    "其他",
)

BUILTIN_SIGN_STYLES: Tuple[str, ...] = (
    "親筆簽名",
    "親筆簽繪",
    "印刷簽",
    "複製簽",
    "其他",
)


def normalize_person_key(raw: Any) -> str:
    s = unicodedata.normalize("NFKC", str(raw or "")).strip().lower()
    return re.sub(r"[\s\u3000・·\-－_＿:：()（）\[\]【】/／\\]+", "", s)


def extract_clean_creator_names(raw: Any) -> List[str]:
    """清理書單／社團中的複合創作者字串（統一委派 core/doujin.py 規則剝除職稱前綴並過濾全部職稱／無效雜訊詞）。"""
    from core.doujin import _AUTHOR_ROLE_PREFIX_RE, is_author_role_noise, strip_jp_furigana_paren

    out: List[str] = []
    seen: set[str] = set()
    for part in _clean_str_list(raw):
        cleaned = strip_jp_furigana_paren(part)
        for _ in range(3):
            nxt = _AUTHOR_ROLE_PREFIX_RE.sub("", cleaned).strip()
            if nxt == cleaned:
                break
            cleaned = nxt
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" ：:()（）[]【】")
        nk = normalize_person_key(cleaned)
        if not cleaned or len(cleaned) > 60 or is_author_role_noise(cleaned) or not nk or nk in seen:
            continue
        seen.add(nk)
        out.append(cleaned)
    return out


def _clean_str_list(raw: Any) -> List[str]:
    if isinstance(raw, str):
        items = re.split(r"[,，、/\n;；|｜]+", raw)
    elif isinstance(raw, list):
        items = [str(x or "") for x in raw]
    else:
        items = []
    out: List[str] = []
    seen: set[str] = set()
    for it in items:
        s = it.strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out


class CollectionRepository:
    def __init__(self, db_path: Optional[str] = None):
        self._explicit_db_path = db_path

    def _resolved(self) -> str:
        p = str(get_db_path(self._explicit_db_path).resolve())
        ensure_db_migrated(p)
        return p

    # ==================== 👤 創作人主檔（persons / person_aliases） ====================

    def upsert_person(self, person: Dict[str, Any]) -> Dict[str, Any]:
        from core.rules.creators import normalize_support_platforms

        db_key = self._resolved()
        now = datetime.now().isoformat(timespec="seconds")
        pid = str(person.get("person_id") or "").strip() or f"per_{uuid.uuid4().hex[:10]}"
        name = str(person.get("display_name") or "").strip()
        if not name:
            raise ValueError("創作人顯示名稱（display_name）不可為空")
        roles = _clean_str_list(person.get("roles") or [])
        links = person.get("links") if isinstance(person.get("links"), dict) else {}
        affiliation = str(person.get("affiliation") or "").strip()
        note = str(person.get("note") or "").strip()
        raw_aliases = person.get("aliases")

        # 保留既有 6 個擴充欄位（避免批次匯入或局部更新時意外清空最愛／贊助／頭像／橫幅）
        existing = self.get_person(pid)
        is_fav = (
            1 if person.get("is_favorite") else 0
            if "is_favorite" in person
            else (1 if (existing and existing.get("is_favorite")) else 0)
        )
        fav_group = (
            str(person.get("favorite_group") or "").strip()
            if "favorite_group" in person
            else str((existing or {}).get("favorite_group") or "")
        )
        if not is_fav:
            fav_group = ""
        is_sup = (
            1 if person.get("is_supporting") else 0
            if "is_supporting" in person
            else (1 if (existing and existing.get("is_supporting")) else 0)
        )
        if "support_platforms" in person:
            sup_plats = normalize_support_platforms(person.get("support_platforms"))
        elif "support_platforms_json" in person:
            sup_plats = normalize_support_platforms(person.get("support_platforms_json"))
        else:
            sup_plats = list((existing or {}).get("support_platforms") or [])
        if not is_sup:
            sup_plats = []
        avatar_media = (
            str(person.get("avatar_media") or "").strip()
            if "avatar_media" in person
            else str((existing or {}).get("avatar_media") or "")
        )
        banner_media = (
            str(person.get("banner_media") or "").strip()
            if "banner_media" in person
            else str((existing or {}).get("banner_media") or "")
        )

        with db_transaction(db_key) as conn:
            conn.execute(
                """
                INSERT INTO persons (
                    person_id, display_name, roles_json, affiliation, links_json, note,
                    is_favorite, favorite_group, is_supporting, support_platforms_json,
                    avatar_media, banner_media, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(person_id) DO UPDATE SET
                    display_name = excluded.display_name,
                    roles_json = excluded.roles_json,
                    affiliation = excluded.affiliation,
                    links_json = excluded.links_json,
                    note = excluded.note,
                    is_favorite = excluded.is_favorite,
                    favorite_group = excluded.favorite_group,
                    is_supporting = excluded.is_supporting,
                    support_platforms_json = excluded.support_platforms_json,
                    avatar_media = excluded.avatar_media,
                    banner_media = excluded.banner_media,
                    updated_at = excluded.updated_at
                """,
                (
                    pid,
                    name,
                    json.dumps(roles, ensure_ascii=False),
                    affiliation,
                    json.dumps(links, ensure_ascii=False),
                    note,
                    is_fav,
                    fav_group,
                    is_sup,
                    json.dumps(sup_plats, ensure_ascii=False),
                    avatar_media,
                    banner_media,
                    now,
                ),
            )
            if raw_aliases is not None:
                conn.execute("DELETE FROM person_aliases WHERE person_id = ?", (pid,))
                seen_ak: set[str] = set()
                alias_list = raw_aliases if isinstance(raw_aliases, list) else _clean_str_list(raw_aliases)
                for al in alias_list:
                    if isinstance(al, dict):
                        aname = str(al.get("alias_name") or "").strip()
                        akind = str(al.get("alias_kind") or "pen_name").strip() or "pen_name"
                    else:
                        aname = str(al or "").strip()
                        akind = "pen_name"
                    ak = normalize_person_key(aname)
                    if not aname or not ak or ak in seen_ak:
                        continue
                    seen_ak.add(ak)
                    conn.execute(
                        "INSERT INTO person_aliases (person_id, alias_name, alias_key, alias_kind) VALUES (?, ?, ?, ?)",
                        (pid, aname, ak, akind),
                    )
        self._invalidate_match_cache()
        return self.get_person(pid) or {
            "person_id": pid,
            "display_name": name,
            "roles": roles,
            "affiliation": affiliation,
            "links": links,
            "note": note,
            "is_favorite": bool(is_fav),
            "favorite_group": fav_group,
            "is_supporting": bool(is_sup),
            "support_platforms": sup_plats,
            "avatar_media": avatar_media,
            "banner_media": banner_media,
            "aliases": [],
            "updated_at": now,
        }

    def _hydrate_person_row(self, conn: Any, row: Any) -> Dict[str, Any]:
        from core.rules.creators import normalize_support_platforms

        d = dict(row)
        d["roles"] = json.loads(d.pop("roles_json", "[]") or "[]")
        d["links"] = json.loads(d.pop("links_json", "{}") or "{}")
        d["is_favorite"] = bool(d.get("is_favorite") or 0)
        d["favorite_group"] = str(d.get("favorite_group") or "").strip()
        d["is_supporting"] = bool(d.get("is_supporting") or 0)
        d["support_platforms"] = normalize_support_platforms(d.pop("support_platforms_json", "[]"))
        d["avatar_media"] = str(d.get("avatar_media") or "").strip()
        d["banner_media"] = str(d.get("banner_media") or "").strip()
        al_rows = conn.execute(
            "SELECT id, alias_name, alias_key, alias_kind FROM person_aliases WHERE person_id = ? ORDER BY id ASC",
            (d["person_id"],),
        ).fetchall()
        d["aliases"] = [dict(a) for a in al_rows]
        d["alias_names"] = [str(a["alias_name"]) for a in al_rows]
        ext_rows = conn.execute(
            "SELECT id, person_id, platform, external_id, profile_url, display_label, updated_at FROM person_external_ids WHERE person_id = ? ORDER BY platform ASC, id ASC",
            (d["person_id"],),
        ).fetchall()
        d["external_ids"] = [dict(e) for e in ext_rows]
        return d

    def _invalidate_match_cache(self) -> None:
        try:
            get_memory_index().invalidate_data_slot(self._resolved(), "collection_match_idx")
        except Exception:
            pass

    def get_person(self, person_id: str) -> Optional[Dict[str, Any]]:
        pid = str(person_id or "").strip()
        if not pid:
            return None
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            row = conn.execute("SELECT * FROM persons WHERE person_id = ?", (pid,)).fetchone()
            if not row:
                return None
            return self._hydrate_person_row(conn, row)

    def list_persons(self, *, query: str = "", role: str = "") -> List[Dict[str, Any]]:
        db_key = self._resolved()
        q = str(query or "").strip().lower()
        r_filter = str(role or "").strip()
        with db_transaction(db_key) as conn:
            rows = conn.execute("SELECT * FROM persons ORDER BY display_name COLLATE NOCASE").fetchall()
            out: List[Dict[str, Any]] = []
            for r in rows:
                p = self._hydrate_person_row(conn, r)
                if r_filter and r_filter not in p["roles"]:
                    continue
                if q:
                    hay = " ".join([
                        p["display_name"],
                        p["affiliation"],
                        " ".join(p["roles"]),
                        " ".join(p["alias_names"]),
                        p["note"],
                    ]).lower()
                    if q not in hay:
                        continue
                out.append(p)
            return out

    def find_persons_by_name(self, name: str) -> List[Dict[str, Any]]:
        want_k = normalize_person_key(name)
        if not want_k:
            return []
        matched: List[Dict[str, Any]] = []
        for p in self.list_persons():
            keys = {normalize_person_key(p["display_name"])} | {
                normalize_person_key(a) for a in p.get("alias_names") or []
            }
            if want_k in keys:
                matched.append(p)
        return matched

    def delete_person(self, person_id: str) -> bool:
        pid = str(person_id or "").strip()
        if not pid:
            return False
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            conn.execute("DELETE FROM person_aliases WHERE person_id = ?", (pid,))
            conn.execute("DELETE FROM person_external_ids WHERE person_id = ?", (pid,))
            # 保留簽名紀錄上的冗餘 signer_name，僅清空失效之 person_id 外鍵
            conn.execute("UPDATE signature_signers SET person_id = '' WHERE person_id = ?", (pid,))
            cur = conn.execute("DELETE FROM persons WHERE person_id = ?", (pid,))
            ok = (cur.rowcount or 0) > 0
        self._invalidate_match_cache()
        return ok

    def merge_persons(self, keep_id: str, absorb_id: str) -> Dict[str, Any]:
        """合併兩筆確認為同一人的創作人主檔（合併身分、別名、連結、所屬並重指全部簽名關聯）。"""
        kid = str(keep_id or "").strip()
        aid = str(absorb_id or "").strip()
        if not kid or not aid or kid == aid:
            raise ValueError("請指定兩個不同的 person_id 進行合併")
        keep = self.get_person(kid)
        absorb = self.get_person(aid)
        if not keep or not absorb:
            raise ValueError("找不到指定的創作人主檔")

        merged_roles = _clean_str_list(list(keep.get("roles") or []) + list(absorb.get("roles") or []))
        merged_links = dict(absorb.get("links") or {})
        merged_links.update({k: v for k, v in (keep.get("links") or {}).items() if v})
        merged_aff = keep.get("affiliation") or absorb.get("affiliation") or ""
        merged_note = keep.get("note") or ""
        if absorb.get("note") and absorb["note"] not in merged_note:
            merged_note = f"{merged_note}\n{absorb['note']}".strip()

        aliases: List[Dict[str, str]] = list(keep.get("aliases") or [])
        aliases.append({"alias_name": absorb["display_name"], "alias_kind": "former"})
        aliases.extend(absorb.get("aliases") or [])

        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            conn.execute(
                "UPDATE signature_signers SET person_id = ? WHERE person_id = ?",
                (kid, aid),
            )
            conn.execute(
                "UPDATE person_external_ids SET person_id = ? WHERE person_id = ?",
                (kid, aid),
            )
            conn.execute("DELETE FROM person_aliases WHERE person_id = ?", (aid,))
            conn.execute("DELETE FROM persons WHERE person_id = ?", (aid,))

        merged_sup_plats = list(dict.fromkeys(
            list(keep.get("support_platforms") or []) + list(absorb.get("support_platforms") or [])
        ))
        updated = self.upsert_person({
            "person_id": kid,
            "display_name": keep["display_name"],
            "roles": merged_roles,
            "affiliation": merged_aff,
            "links": merged_links,
            "note": merged_note,
            "is_favorite": bool(keep.get("is_favorite") or absorb.get("is_favorite")),
            "favorite_group": keep.get("favorite_group") or absorb.get("favorite_group") or "",
            "is_supporting": bool(keep.get("is_supporting") or absorb.get("is_supporting")),
            "support_platforms": merged_sup_plats,
            "avatar_media": keep.get("avatar_media") or absorb.get("avatar_media") or "",
            "banner_media": keep.get("banner_media") or absorb.get("banner_media") or "",
            "aliases": aliases,
        })
        return {"ok": True, "merged_person": updated, "absorbed_person_id": aid}

    def set_person_flags(
        self,
        person_id: str,
        *,
        is_favorite: Optional[bool] = None,
        favorite_group: Optional[str] = None,
        is_supporting: Optional[bool] = None,
        support_platforms: Optional[Any] = None,
    ) -> Optional[Dict[str, Any]]:
        """快速切換創作人的最愛／最愛分群／贊助中與多平台標記，不影響其餘資料。"""
        p = self.get_person(person_id)
        if not p:
            return None
        upd = dict(p)
        if is_favorite is not None:
            upd["is_favorite"] = bool(is_favorite)
        if favorite_group is not None:
            upd["favorite_group"] = str(favorite_group or "").strip()
        if is_supporting is not None:
            upd["is_supporting"] = bool(is_supporting)
        if support_platforms is not None:
            upd["support_platforms"] = support_platforms
        return self.upsert_person(upd)

    def list_favorite_groups(self) -> List[str]:
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            rows = conn.execute(
                "SELECT DISTINCT favorite_group FROM persons WHERE is_favorite = 1 AND favorite_group != '' ORDER BY favorite_group COLLATE NOCASE"
            ).fetchall()
            return [str(r["favorite_group"]) for r in rows]

    def split_alias_to_new_person(
        self,
        person_id: str,
        alias_name: str,
        *,
        new_display_name: str = "",
        roles: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """將某個誤合併之別名拆出獨立建立新的創作人主檔（處理同名不同人）。"""
        pid = str(person_id or "").strip()
        aname = str(alias_name or "").strip()
        src = self.get_person(pid)
        if not src:
            raise ValueError(f"找不到創作人：{pid}")
        if not aname:
            raise ValueError("請指定要拆分的別名")
        ak = normalize_person_key(aname)
        remain_aliases = [
            a for a in (src.get("aliases") or []) if normalize_person_key(a.get("alias_name")) != ak
        ]
        self.upsert_person({**src, "aliases": remain_aliases})
        new_p = self.upsert_person({
            "display_name": str(new_display_name or aname).strip(),
            "roles": _clean_str_list(roles if roles is not None else src.get("roles") or ["作者"]),
            "aliases": [],
        })
        return {"ok": True, "source_person": self.get_person(pid), "new_person": new_p}

    # ==================== 🔗 繪師／創作人外部站點 ID 獨立表（person_external_ids，Schema v2） ====================

    def upsert_person_external_id(
        self,
        *,
        person_id: str = "",
        artist_name: str = "",
        platform: str,
        external_id: str,
        profile_url: str = "",
        display_label: str = "",
        auto_create_person: bool = False,
    ) -> Dict[str, Any]:
        """建立或更新創作人外部站點 ID（支援 melonbooks / toranoana / pixiv / x / booth / dlsite / other）。"""
        plat = str(platform or "").strip().lower()
        eid = str(external_id or "").strip()
        if not plat or not eid:
            raise ValueError("platform 與 external_id 不可為空")
        pid = str(person_id or "").strip()
        label = str(display_label or artist_name or "").strip()
        if not pid and label:
            hits = self.find_persons_by_name(label)
            if hits:
                pid = str(hits[0]["person_id"])
            elif auto_create_person:
                created = self.upsert_person({"display_name": label, "roles": ["繪師"]})
                pid = str(created["person_id"])
        if not pid:
            raise ValueError("找不到對應的創作人主檔（請先指定 person_id 或開啟 auto_create_person）")

        db_key = self._resolved()
        now = datetime.now().isoformat(timespec="seconds")
        with db_transaction(db_key) as conn:
            conn.execute(
                """
                INSERT INTO person_external_ids (person_id, platform, external_id, profile_url, display_label, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(platform, external_id) DO UPDATE SET
                    person_id = excluded.person_id,
                    profile_url = CASE WHEN excluded.profile_url != '' THEN excluded.profile_url ELSE person_external_ids.profile_url END,
                    display_label = CASE WHEN excluded.display_label != '' THEN excluded.display_label ELSE person_external_ids.display_label END,
                    updated_at = excluded.updated_at
                """,
                (pid, plat, eid, str(profile_url or "").strip(), label, now),
            )
            row = conn.execute(
                "SELECT id, person_id, platform, external_id, profile_url, display_label, updated_at FROM person_external_ids WHERE platform = ? AND external_id = ?",
                (plat, eid),
            ).fetchone()
        self._invalidate_match_cache()
        return dict(row) if row else {
            "person_id": pid, "platform": plat, "external_id": eid,
            "profile_url": str(profile_url or "").strip(), "display_label": label, "updated_at": now,
        }

    def list_person_external_ids(self, person_id: str = "") -> List[Dict[str, Any]]:
        db_key = self._resolved()
        pid = str(person_id or "").strip()
        with db_transaction(db_key) as conn:
            if pid:
                rows = conn.execute(
                    "SELECT id, person_id, platform, external_id, profile_url, display_label, updated_at FROM person_external_ids WHERE person_id = ? ORDER BY platform ASC, id ASC",
                    (pid,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, person_id, platform, external_id, profile_url, display_label, updated_at FROM person_external_ids ORDER BY person_id ASC, platform ASC, id ASC"
                ).fetchall()
        return [dict(r) for r in rows]

    def find_person_by_external_id(self, platform: str, external_id: str) -> Optional[Dict[str, Any]]:
        plat = str(platform or "").strip().lower()
        eid = str(external_id or "").strip()
        if not plat or not eid:
            return None
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            row = conn.execute(
                "SELECT person_id FROM person_external_ids WHERE platform = ? AND external_id = ?",
                (plat, eid),
            ).fetchone()
        if not row:
            return None
        return self.get_person(str(row["person_id"]))

    def delete_person_external_id(self, ext_row_id: int) -> bool:
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            cur = conn.execute("DELETE FROM person_external_ids WHERE id = ?", (int(ext_row_id),))
            ok = (cur.rowcount or 0) > 0
        self._invalidate_match_cache()
        return ok

    def build_fast_match_index(self) -> Dict[str, Any]:
        """建立 O(1) 記憶體比對索引（供 MemoryIndex 快取，多本列表頁百筆批次查重 < 30ms！）。"""
        persons = self.list_persons()
        sigs = self.list_signatures(public_only=False)
        by_name_k: Dict[str, set[str]] = defaultdict(set)
        by_ext_id: Dict[str, str] = {}
        person_keys: Dict[str, set[str]] = {}
        for p in persons:
            pid = str(p.get("person_id") or "")
            if not pid:
                continue
            pks = {normalize_person_key(p.get("display_name"))} | {
                normalize_person_key(a) for a in (p.get("alias_names") or [])
            }
            pks.discard("")
            person_keys[pid] = pks
            for k in pks:
                by_name_k[k].add(pid)
            for ex in (p.get("external_ids") or []):
                plat = str(ex.get("platform") or "").strip().lower()
                eid = str(ex.get("external_id") or "").strip()
                if plat and eid:
                    by_ext_id[f"{plat}::{eid}"] = pid

        sig_by_pid: Dict[str, List[Dict[str, str]]] = defaultdict(list)
        sig_by_name_k: Dict[str, List[Dict[str, str]]] = defaultdict(list)
        for s in sigs:
            entry = {
                "signature_id": str(s.get("signature_id") or ""),
                "item_title": str(s.get("item_title") or ""),
                "linked_record_id": str(s.get("linked_record_id") or ""),
            }
            for sn in (s.get("signers") or []):
                spid = str(sn.get("person_id") or "").strip()
                if spid:
                    sig_by_pid[spid].append(entry)
                snk = normalize_person_key(sn.get("signer_name"))
                if snk:
                    sig_by_name_k[snk].append(entry)

        return {
            "by_name_k": dict(by_name_k),
            "by_ext_id": by_ext_id,
            "person_keys": person_keys,
            "sig_by_pid": dict(sig_by_pid),
            "sig_by_name_k": dict(sig_by_name_k),
        }

    # ==================== 🚫 非相同創作者／排除自動匯入名單（儲存於 decisions 表） ====================

    def list_ignored_persons(self) -> List[Dict[str, Any]]:
        """列出已設定「永不再自動匯入」的名稱清單（儲存於 decisions.decision_type='person_ignored'）。"""
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            rows = conn.execute(
                "SELECT decision_key, payload_json, decided_at FROM decisions WHERE decision_type = 'person_ignored' ORDER BY decided_at DESC"
            ).fetchall()
        out: List[Dict[str, Any]] = []
        for r in rows:
            try:
                p = json.loads(r["payload_json"] or "{}")
            except Exception:
                p = {}
            nk = str(r["decision_key"] or "").replace("person_ignore:", "", 1)
            out.append({
                "name_key": nk,
                "name": str(p.get("name") or nk),
                "reason": str(p.get("reason") or ""),
                "decided_at": str(r["decided_at"] or ""),
            })
        return out

    def get_ignored_person_keys(self) -> set[str]:
        return {x["name_key"] for x in self.list_ignored_persons() if x.get("name_key")}

    def ignore_person_name(self, name: str, reason: str = "") -> Dict[str, Any]:
        clean = str(name or "").strip()
        nk = normalize_person_key(clean)
        if not nk:
            raise ValueError("欲排除之名稱不可為空")
        db_key = self._resolved()
        now = datetime.now().isoformat(timespec="seconds")
        dkey = f"person_ignore:{nk}"
        payload = {"name": clean, "reason": str(reason or "").strip()}
        with db_transaction(db_key) as conn:
            conn.execute(
                """
                INSERT INTO decisions (decision_key, decision_type, title_hash, payload_json, decided_at)
                VALUES (?, 'person_ignored', '', ?, ?)
                ON CONFLICT(decision_key) DO UPDATE SET
                    decision_type = 'person_ignored',
                    payload_json = excluded.payload_json,
                    decided_at = excluded.decided_at
                """,
                (dkey, json.dumps(payload, ensure_ascii=False), now),
            )
        return {"ok": True, "name_key": nk, "name": clean, "reason": payload["reason"], "decided_at": now}

    def unignore_person_name(self, name_or_key: str) -> bool:
        raw = str(name_or_key or "").strip()
        nk = normalize_person_key(raw)
        if not nk and not raw:
            return False
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            cur = conn.execute(
                "DELETE FROM decisions WHERE decision_type = 'person_ignored' AND decision_key IN (?, ?)",
                (f"person_ignore:{nk}", f"person_ignore:{raw}"),
            )
            return (cur.rowcount or 0) > 0

    def _collect_library_creator_buckets(
        self,
        sheet_state: Optional[Dict[str, Any]],
        circles: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Dict[str, Any]]:
        buckets: Dict[str, Dict[str, Any]] = {}

        def _touch(
            raw_name: str,
            role: str,
            *,
            circle_name: str = "",
            link_map: Optional[Dict[str, str]] = None,
            is_book: bool = False,
            is_doujin: bool = False,
        ):
            for nm in extract_clean_creator_names(raw_name):
                nk = normalize_person_key(nm)
                if not nk:
                    continue
                rec = buckets.setdefault(
                    nk,
                    {
                        "display_name": nm,
                        "roles": set(),
                        "circles": set(),
                        "book_count": 0,
                        "commercial_count": 0,
                        "doujin_count": 0,
                        "links": {},
                    },
                )
                rec["roles"].add(role)
                if circle_name:
                    rec["circles"].add(circle_name)
                if is_book:
                    rec["book_count"] += 1
                    if is_doujin:
                        rec["doujin_count"] += 1
                    else:
                        rec["commercial_count"] += 1
                if link_map:
                    for lk, lv in link_map.items():
                        if lv and not rec["links"].get(lk):
                            rec["links"][lk] = lv

        st = sheet_state or {}
        for sec in ("purchased", "wishlist", "ebook_wishlist"):
            for r in (st.get(sec) or []):
                if not isinstance(r, dict):
                    continue
                cir = str(r.get("社團") or "").strip()
                is_dj = bool(cir)
                au = str(r.get("作者") or "").strip()
                ill = str(r.get("繪師") or "").strip()
                if au:
                    _touch(au, "作者", circle_name=cir, is_book=True, is_doujin=is_dj)
                if ill:
                    _touch(ill, "繪師", circle_name=cir, is_book=True, is_doujin=is_dj)

        for c in (circles or []):
            if not isinstance(c, dict):
                continue
            cname = str(c.get("circle_name") or "").strip()
            lmap = {
                "pixiv": str(c.get("pixiv_url") or "").strip(),
                "twitter": str(c.get("twitter_url") or "").strip(),
                "site": str(c.get("site_url") or "").strip(),
            }
            for a in (c.get("authors") or []):
                _touch(str(a), "繪師", circle_name=cname, link_map=lmap, is_book=False, is_doujin=True)
        return buckets

    def suggest_person_drafts(
        self,
        sheet_state: Optional[Dict[str, Any]],
        circles: Optional[List[Dict[str, Any]]] = None,
        *,
        limit: int = 0,
    ) -> List[Dict[str, Any]]:
        """
        從書單（作者／繪師）與同人社團清單自動掃描「尚未建檔的創作人初稿建議」：
        - 自動排除已建檔（含別名）與已加入排除名單（ignored_persons）的名稱
        - limit <= 0 時回傳全部候選（不截斷 100 筆）
        """
        existing_keys: set[str] = set()
        for p in self.list_persons():
            existing_keys.add(normalize_person_key(p["display_name"]))
            for a in p.get("alias_names") or []:
                existing_keys.add(normalize_person_key(a))
        ignored_keys = self.get_ignored_person_keys()

        buckets = self._collect_library_creator_buckets(sheet_state, circles)
        drafts = []
        for nk, rec in buckets.items():
            if nk in existing_keys or nk in ignored_keys:
                continue
            drafts.append({
                "key": nk,
                "display_name": rec["display_name"],
                "roles": sorted(rec["roles"]),
                "affiliation": " / ".join(sorted(rec["circles"])[:3]),
                "circles": sorted(rec["circles"]),
                "book_count": rec["book_count"],
                "commercial_count": rec["commercial_count"],
                "doujin_count": rec["doujin_count"],
                "links": rec["links"],
            })
        drafts.sort(key=lambda x: (-x["book_count"], -len(x["circles"]), x["display_name"].lower()))
        if limit and int(limit) > 0:
            return drafts[: int(limit)]
        return drafts

    def auto_sync_persons_from_library(
        self,
        sheet_state: Optional[Dict[str, Any]],
        circles: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """
        方案 B（自動增量匯入 ＋ 手動觸發共用）：
        - 依正規化名稱將全書庫作者、繪師與同人社團作者整併匯入 persons 表
        - 嚴格跳過 ignored_persons（使用者明確移除排除的非創作者／雜訊詞永不復活）
        - 既有人物僅安全補齊新發現的身分、社團所屬或空白連結，絕不覆蓋使用者手動備註或別名！
        """
        ignored_keys = self.get_ignored_person_keys()
        existing_persons = self.list_persons()
        key_to_person: Dict[str, Dict[str, Any]] = {}
        for p in existing_persons:
            key_to_person[normalize_person_key(p["display_name"])] = p
            for a in p.get("alias_names") or []:
                ak = normalize_person_key(a)
                if ak and ak not in key_to_person:
                    key_to_person[ak] = p

        buckets = self._collect_library_creator_buckets(sheet_state, circles)
        created = 0
        updated = 0
        skipped_ignored = 0

        for nk, rec in buckets.items():
            if nk in ignored_keys:
                skipped_ignored += 1
                continue
            hit = key_to_person.get(nk)
            if not hit:
                saved = self.upsert_person({
                    "display_name": rec["display_name"],
                    "roles": sorted(rec["roles"]),
                    "affiliation": " / ".join(sorted(rec["circles"])[:3]),
                    "links": rec["links"],
                })
                key_to_person[nk] = saved
                created += 1
            else:
                old_roles = list(hit.get("roles") or [])
                new_roles = _clean_str_list(old_roles + sorted(rec["roles"]))
                old_aff = str(hit.get("affiliation") or "").strip()
                new_aff = old_aff or " / ".join(sorted(rec["circles"])[:3])
                old_links = dict(hit.get("links") or {})
                merged_links = dict(old_links)
                for lk, lv in (rec.get("links") or {}).items():
                    if lv and not merged_links.get(lk):
                        merged_links[lk] = lv
                if (new_roles != old_roles) or (new_aff != old_aff) or (merged_links != old_links):
                    saved = self.upsert_person({
                        **hit,
                        "roles": new_roles,
                        "affiliation": new_aff,
                        "links": merged_links,
                    })
                    key_to_person[nk] = saved
                    updated += 1

        return {
            "ok": True,
            "created": created,
            "updated": updated,
            "skipped_ignored": skipped_ignored,
            "total_persons": len(self.list_persons()),
        }

    def attach_work_counts_to_persons(
        self,
        persons: List[Dict[str, Any]],
        sheet_state: Optional[Dict[str, Any]],
        circles: Optional[List[Dict[str, Any]]],
        signatures: Optional[List[Dict[str, Any]]],
        *,
        public_mode: bool = False,
    ) -> List[Dict[str, Any]]:
        """批次計算每位創作人的商業書數、同人書數、社團數、簽名數與代表作書封，供海報圖卡呈現與排序。"""
        from core.cover_vault import build_local_cover_index, get_local_cover_url_from_index
        from core.normalizer import normalize_isbn

        st = sheet_state or {}
        cloud_covs = st.get("cover_urls") if isinstance(st.get("cover_urls"), dict) else {}
        cover_idx = build_local_cover_index()

        # 建立 key -> circle_keys 映射與 key -> book counters + 代表書封／最新日期
        circle_by_author_k: Dict[str, set[str]] = defaultdict(set)
        for c in (circles or []):
            if not isinstance(c, dict):
                continue
            ck = normalize_person_key(c.get("circle_name"))
            if not ck:
                continue
            for a in (c.get("authors") or []):
                for nm in extract_clean_creator_names(a):
                    circle_by_author_k[normalize_person_key(nm)].add(ck)

        com_by_k: Dict[str, set[str]] = defaultdict(set)
        dj_by_k: Dict[str, set[str]] = defaultdict(set)
        dj_by_ck: Dict[str, set[str]] = defaultdict(set)
        com_cov_by_k: Dict[str, Tuple[str, str]] = {}
        dj_cov_by_k: Dict[str, Tuple[str, str]] = {}
        dj_cov_by_ck: Dict[str, Tuple[str, str]] = {}
        latest_date_by_k: Dict[str, str] = {}

        def _upd_cov(bucket: Dict[str, Tuple[str, str]], k: str, dt: str, url: str) -> None:
            if not k or not url:
                return
            cur = bucket.get(k)
            if cur is None or dt > cur[0]:
                bucket[k] = (dt, url)

        for sec in ("purchased", "wishlist", "ebook_wishlist"):
            for idx_i, r in enumerate(st.get(sec) or []):
                if not isinstance(r, dict):
                    continue
                rid = str(r.get("系統ID") or "").strip()
                bid = rid or f"{sec}_{idx_i}_{r.get('書名', '')}"
                cir = str(r.get("社團") or "").strip()
                ck = normalize_person_key(cir)
                dt = str(r.get("購買日期") or r.get("出版日") or "").strip()[:10]
                bk = str(r.get("辨識鍵") or "").strip()
                isbn = normalize_isbn(str(r.get("ISBN") or ""))
                title = str(r.get("書名") or "").strip()
                cov_u = (
                    get_local_cover_url_from_index(cover_idx, isbn=isbn, book_key=bk, record_id=rid, title=title)
                    or str(cloud_covs.get(rid) or cloud_covs.get(isbn) or cloud_covs.get(bk) or "").strip()
                    or str(r.get("_cover_url") or "").strip()
                )
                names = extract_clean_creator_names(r.get("作者") or "") + extract_clean_creator_names(r.get("繪師") or "")
                if ck:
                    dj_by_ck[ck].add(bid)
                    if cov_u:
                        _upd_cov(dj_cov_by_ck, ck, dt, cov_u)
                    for nm in names:
                        nk = normalize_person_key(nm)
                        dj_by_k[nk].add(bid)
                        if dt > latest_date_by_k.get(nk, ""):
                            latest_date_by_k[nk] = dt
                        if cov_u:
                            _upd_cov(dj_cov_by_k, nk, dt, cov_u)
                else:
                    for nm in names:
                        nk = normalize_person_key(nm)
                        com_by_k[nk].add(bid)
                        if dt > latest_date_by_k.get(nk, ""):
                            latest_date_by_k[nk] = dt
                        if cov_u:
                            _upd_cov(com_cov_by_k, nk, dt, cov_u)

        sig_by_pid: Dict[str, set[str]] = defaultdict(set)
        sig_by_k: Dict[str, set[str]] = defaultdict(set)
        for s in (signatures or []):
            sid = str(s.get("signature_id") or "")
            if not sid:
                continue
            for sn in (s.get("signers") or []):
                spid = str(sn.get("person_id") or "").strip()
                if spid:
                    sig_by_pid[spid].add(sid)
                snk = normalize_person_key(sn.get("signer_name"))
                if snk:
                    sig_by_k[snk].add(sid)

        for p in persons:
            pid = str(p.get("person_id") or "")
            keys = {normalize_person_key(p.get("display_name"))} | {
                normalize_person_key(a) for a in (p.get("alias_names") or [])
            }
            keys.discard("")
            c_books: set[str] = set()
            d_books: set[str] = set()
            c_circles: set[str] = set()
            sigs: set[str] = set(sig_by_pid.get(pid) or set())
            best_com: Optional[Tuple[str, str]] = None
            best_dj: Optional[Tuple[str, str]] = None
            best_dt = str(p.get("updated_at") or "")[:10]
            for k in keys:
                c_books |= com_by_k.get(k, set())
                d_books |= dj_by_k.get(k, set())
                c_circles |= circle_by_author_k.get(k, set())
                sigs |= sig_by_k.get(k, set())
                if latest_date_by_k.get(k, "") > best_dt:
                    best_dt = latest_date_by_k[k]
                cc = com_cov_by_k.get(k)
                if cc and (best_com is None or cc[0] > best_com[0]):
                    best_com = cc
                dc = dj_cov_by_k.get(k)
                if dc and (best_dj is None or dc[0] > best_dj[0]):
                    best_dj = dc
            for ck in c_circles:
                d_books |= dj_by_ck.get(ck, set())
                dc2 = dj_cov_by_ck.get(ck)
                if dc2 and (best_dj is None or dc2[0] > best_dj[0]):
                    best_dj = dc2

            rep_url = ""
            rep_is_dj = False
            if best_com:
                rep_url = best_com[1]
                rep_is_dj = False
            elif best_dj and not public_mode:
                rep_url = best_dj[1]
                rep_is_dj = True

            p["commercial_count"] = len(c_books)
            p["doujin_count"] = len(d_books)
            p["circle_count"] = len(c_circles)
            p["signature_count"] = len(sigs)
            p["total_works"] = len(c_books) + len(d_books) + len(sigs)
            p["rep_cover_url"] = rep_url
            p["rep_cover_is_doujin"] = rep_is_dj
            p["latest_date"] = best_dt
        return persons

    # ==================== ✍️ 簽名收藏（signatures / signature_signers） ====================

    def upsert_signature(self, sig: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
        """建立或更新單筆簽名收藏（支援多人聯簽與 public/private 隱私分流），回傳 (saved_sig, prev_visibility)。"""
        db_key = self._resolved()
        now = datetime.now().isoformat(timespec="seconds")
        sid = str(sig.get("signature_id") or "").strip() or f"sig_{uuid.uuid4().hex[:10]}"
        title = str(sig.get("item_title") or "").strip()
        if not title:
            raise ValueError("簽名物品名稱（item_title）不可為空")
        vis = str(sig.get("visibility") or "public").strip().lower()
        if vis not in ("public", "private"):
            vis = "public"
        item_type = str(sig.get("item_type") or "書籍").strip() or "書籍"
        sign_style = str(sig.get("sign_style") or "親筆簽名").strip() or "親筆簽名"
        media_keys = [str(x).strip() for x in (sig.get("media_keys") or []) if str(x).strip()]
        has_ded = 1 if sig.get("has_dedication") else 0
        ded_txt = str(sig.get("dedication_text") or "").strip()
        raw_signers = sig.get("signers")

        prev_vis = ""
        with db_transaction(db_key) as conn:
            old = conn.execute("SELECT visibility FROM signatures WHERE signature_id = ?", (sid,)).fetchone()
            if old:
                prev_vis = str(old["visibility"] or "public")
            conn.execute(
                """
                INSERT INTO signatures (
                    signature_id, visibility, item_title, item_type, linked_record_id,
                    sign_style, has_dedication, dedication_text, acquire_method, event_name,
                    acquired_at, location, condition, proof_note, media_keys_json,
                    purchase_price, estimated_value, note, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(signature_id) DO UPDATE SET
                    visibility = excluded.visibility,
                    item_title = excluded.item_title,
                    item_type = excluded.item_type,
                    linked_record_id = excluded.linked_record_id,
                    sign_style = excluded.sign_style,
                    has_dedication = excluded.has_dedication,
                    dedication_text = excluded.dedication_text,
                    acquire_method = excluded.acquire_method,
                    event_name = excluded.event_name,
                    acquired_at = excluded.acquired_at,
                    location = excluded.location,
                    condition = excluded.condition,
                    proof_note = excluded.proof_note,
                    media_keys_json = excluded.media_keys_json,
                    purchase_price = excluded.purchase_price,
                    estimated_value = excluded.estimated_value,
                    note = excluded.note,
                    updated_at = excluded.updated_at
                """,
                (
                    sid,
                    vis,
                    title,
                    item_type,
                    str(sig.get("linked_record_id") or "").strip(),
                    sign_style,
                    has_ded,
                    ded_txt,
                    str(sig.get("acquire_method") or "").strip(),
                    str(sig.get("event_name") or "").strip(),
                    str(sig.get("acquired_at") or "").strip()[:10],
                    str(sig.get("location") or "").strip(),
                    str(sig.get("condition") or "").strip(),
                    str(sig.get("proof_note") or "").strip(),
                    json.dumps(media_keys, ensure_ascii=False),
                    int(sig.get("purchase_price") or 0),
                    int(sig.get("estimated_value") or 0),
                    str(sig.get("note") or "").strip(),
                    now,
                ),
            )
            if raw_signers is not None:
                conn.execute("DELETE FROM signature_signers WHERE signature_id = ?", (sid,))
                s_list = raw_signers if isinstance(raw_signers, list) else []
                for sn in s_list:
                    if isinstance(sn, str):
                        sname = sn.strip()
                        spid = ""
                        srole = ""
                    elif isinstance(sn, dict):
                        sname = str(sn.get("signer_name") or "").strip()
                        spid = str(sn.get("person_id") or "").strip()
                        srole = str(sn.get("role_at_event") or "").strip()
                    else:
                        continue
                    if not sname:
                        continue
                    conn.execute(
                        "INSERT INTO signature_signers (signature_id, person_id, signer_name, role_at_event) VALUES (?, ?, ?, ?)",
                        (sid, spid, sname, srole),
                    )
        saved = self.get_signature(sid, public_only=False)
        self._invalidate_match_cache()
        return (saved or {**sig, "signature_id": sid, "visibility": vis}), prev_vis

    def _hydrate_sig_row(self, conn: Any, row: Any) -> Dict[str, Any]:
        d = dict(row)
        d["media_keys"] = json.loads(d.pop("media_keys_json", "[]") or "[]")
        d["has_dedication"] = bool(d.get("has_dedication"))
        s_rows = conn.execute(
            "SELECT id, person_id, signer_name, role_at_event FROM signature_signers WHERE signature_id = ? ORDER BY id ASC",
            (d["signature_id"],),
        ).fetchall()
        d["signers"] = [dict(s) for s in s_rows]
        d["signer_names"] = [str(s["signer_name"]) for s in s_rows]
        return d

    def get_signature(self, signature_id: str, *, public_only: bool = False) -> Optional[Dict[str, Any]]:
        sid = str(signature_id or "").strip()
        if not sid:
            return None
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            row = conn.execute("SELECT * FROM signatures WHERE signature_id = ?", (sid,)).fetchone()
            if not row:
                return None
            sig = self._hydrate_sig_row(conn, row)
            if public_only and sig.get("visibility") != "public":
                return None
            return sig

    def list_signatures(
        self,
        *,
        public_only: bool = False,
        visibility: str = "",
        role: str = "",
        item_type: str = "",
        query: str = "",
        person_id: str = "",
    ) -> List[Dict[str, Any]]:
        db_key = self._resolved()
        vis_f = "public" if public_only else str(visibility or "").strip().lower()
        role_f = str(role or "").strip()
        type_f = str(item_type or "").strip()
        q = str(query or "").strip().lower()
        pid_f = str(person_id or "").strip()

        with db_transaction(db_key) as conn:
            if vis_f in ("public", "private"):
                rows = conn.execute(
                    "SELECT * FROM signatures WHERE visibility = ? ORDER BY acquired_at DESC, updated_at DESC",
                    (vis_f,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM signatures ORDER BY acquired_at DESC, updated_at DESC"
                ).fetchall()
            out: List[Dict[str, Any]] = []
            for r in rows:
                s = self._hydrate_sig_row(conn, r)
                if type_f and s.get("item_type") != type_f:
                    continue
                if role_f and not any(str(sn.get("role_at_event") or "") == role_f for sn in s["signers"]):
                    continue
                if pid_f and not any(str(sn.get("person_id") or "") == pid_f for sn in s["signers"]):
                    continue
                if q:
                    hay = " ".join([
                        s.get("item_title") or "",
                        s.get("item_type") or "",
                        s.get("event_name") or "",
                        s.get("location") or "",
                        s.get("note") or "",
                        " ".join(s.get("signer_names") or []),
                    ]).lower()
                    if q not in hay:
                        continue
                out.append(s)
            return out

    def delete_signature(self, signature_id: str) -> Optional[Dict[str, Any]]:
        sid = str(signature_id or "").strip()
        if not sid:
            return None
        existing = self.get_signature(sid, public_only=False)
        if not existing:
            return None
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            conn.execute("DELETE FROM signature_signers WHERE signature_id = ?", (sid,))
            conn.execute("DELETE FROM signatures WHERE signature_id = ?", (sid,))
        self._invalidate_match_cache()
        return existing

    def convert_signed_books_to_signatures(self, sheet_state: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """v5.1.3：僅將已購書庫中標記為「簽名書=是」之書籍一鍵匯入簽名收藏館並透過 linked_record_id 雙向連動（冪等防重、無來源亦自動收錄）。"""
        from core.normalizer import parse_book_note_tags
        from core.rules.title import is_confirmed_signed_book

        st = sheet_state or {}
        existing = self.list_signatures(public_only=False)
        existing_linked = {str(s.get("linked_record_id") or "").strip() for s in existing if s.get("linked_record_id")}

        # 建立人名對照表方便自動連結既有創作人主檔
        person_by_key: Dict[str, Tuple[str, str]] = {}
        for p in self.list_persons():
            pid = p["person_id"]
            role0 = (p.get("roles") or [""])[0]
            person_by_key[normalize_person_key(p["display_name"])] = (pid, role0)
            for a in p.get("alias_names") or []:
                person_by_key[normalize_person_key(a)] = (pid, role0)

        created = 0
        skipped = 0
        for r in (st.get("purchased") or []):
            if not isinstance(r, dict):
                continue
            if not is_confirmed_signed_book(r):
                continue
            rid = str(r.get("系統ID") or "").strip()
            title = str(r.get("書名") or "").strip()
            if not title:
                continue
            if rid and rid in existing_linked:
                skipped += 1
                continue

            signers: List[Dict[str, str]] = []
            ill_names = _clean_str_list(r.get("繪師") or "")
            au_names = _clean_str_list(r.get("作者") or "")
            for nm in ill_names:
                pid_m, role_m = person_by_key.get(normalize_person_key(nm), ("", "繪師"))
                signers.append({"person_id": pid_m, "signer_name": nm, "role_at_event": role_m or "繪師"})
            for nm in au_names:
                if any(normalize_person_key(x["signer_name"]) == normalize_person_key(nm) for x in signers):
                    continue
                pid_m, role_m = person_by_key.get(normalize_person_key(nm), ("", "作者"))
                signers.append({"person_id": pid_m, "signer_name": nm, "role_at_event": role_m or "作者"})

            raw_note = str(r.get("備註") or "")
            parsed_tags = parse_book_note_tags(raw_note)
            event_name = str(parsed_tags.get("event_name") or "").strip()
            acquire_method = str(r.get("書店來源") or "").strip()

            self.upsert_signature({
                "visibility": "public",
                "item_title": title,
                "item_type": "書籍",
                "linked_record_id": rid,
                "sign_style": "親筆簽名",
                "acquire_method": acquire_method,
                "event_name": event_name,
                "acquired_at": str(r.get("購買日期") or r.get("出版日") or "")[:10],
                "location": str(r.get("書櫃位置") or ""),
                "condition": str(r.get("書況") or ""),
                "note": raw_note,
                "signers": signers,
            })
            if rid:
                existing_linked.add(rid)
            created += 1

        return {"created": created, "skipped": skipped}

    def sync_linked_signatures_for_book_changes(self, changes: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        v5.1.3：當書籍於「書名一致化」或「編輯書籍」變動時，自動同步以 linked_record_id 關聯之簽名收藏：
        - 若該書取消 `簽名書` 標記（signed_book == ""）：
          * 若關聯簽名尚無自訂上傳實拍圖（media_keys 為空），自動移除該筆關聯簽名避免殘留；
          * 若已上傳實體實拍圖，安全保留避免誤刪使用者照片（計入 preserved_with_media）。
        - 若該書書名已更新（new_title 非空且與簽名原標題不同）：自動同步更新簽名館物品名稱。
        """
        if not changes:
            return {"removed": 0, "renamed": 0, "preserved_with_media": 0}
        by_rid: Dict[str, Dict[str, Any]] = {}
        for ch in changes:
            if not isinstance(ch, dict):
                continue
            rid = str(ch.get("record_id") or "").strip()
            if not rid:
                continue
            prev = by_rid.get(rid) or {}
            if "signed_book" in ch and ch["signed_book"] is not None:
                prev["signed_book"] = str(ch["signed_book"]).strip()
            if ch.get("new_title"):
                prev["new_title"] = str(ch["new_title"]).strip()
            by_rid[rid] = prev
        if not by_rid:
            return {"removed": 0, "renamed": 0, "preserved_with_media": 0}

        db_key = self._resolved()
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        removed = 0
        renamed = 0
        preserved_with_media = 0

        existing_sigs = self.list_signatures(public_only=False)
        to_delete_ids: List[str] = []
        to_rename: List[Tuple[str, str]] = []

        for s in existing_sigs:
            lrid = str(s.get("linked_record_id") or "").strip()
            if not lrid or lrid not in by_rid:
                continue
            spec = by_rid[lrid]
            sid = str(s.get("signature_id") or "")
            if not sid:
                continue
            if spec.get("signed_book") == "":
                if s.get("media_keys"):
                    preserved_with_media += 1
                else:
                    to_delete_ids.append(sid)
                    continue
            nt = str(spec.get("new_title") or "").strip()
            if nt and nt != str(s.get("item_title") or "").strip():
                to_rename.append((nt, sid))

        if to_delete_ids or to_rename:
            with db_transaction(db_key) as conn:
                for sid in to_delete_ids:
                    conn.execute("DELETE FROM signature_signers WHERE signature_id = ?", (sid,))
                    conn.execute("DELETE FROM signatures WHERE signature_id = ?", (sid,))
                    removed += 1
                for nt, sid in to_rename:
                    conn.execute(
                        "UPDATE signatures SET item_title = ?, updated_at = ? WHERE signature_id = ?",
                        (nt, now, sid),
                    )
                    renamed += 1
            self._invalidate_match_cache()

        return {
            "removed": removed,
            "renamed": renamed,
            "preserved_with_media": preserved_with_media,
        }
