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

        with db_transaction(db_key) as conn:
            conn.execute(
                """
                INSERT INTO persons (person_id, display_name, roles_json, affiliation, links_json, note, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(person_id) DO UPDATE SET
                    display_name = excluded.display_name,
                    roles_json = excluded.roles_json,
                    affiliation = excluded.affiliation,
                    links_json = excluded.links_json,
                    note = excluded.note,
                    updated_at = excluded.updated_at
                """,
                (
                    pid,
                    name,
                    json.dumps(roles, ensure_ascii=False),
                    affiliation,
                    json.dumps(links, ensure_ascii=False),
                    note,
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
        return self.get_person(pid) or {
            "person_id": pid,
            "display_name": name,
            "roles": roles,
            "affiliation": affiliation,
            "links": links,
            "note": note,
            "aliases": [],
            "updated_at": now,
        }

    def _hydrate_person_row(self, conn: Any, row: Any) -> Dict[str, Any]:
        d = dict(row)
        d["roles"] = json.loads(d.pop("roles_json", "[]") or "[]")
        d["links"] = json.loads(d.pop("links_json", "{}") or "{}")
        al_rows = conn.execute(
            "SELECT id, alias_name, alias_key, alias_kind FROM person_aliases WHERE person_id = ? ORDER BY id ASC",
            (d["person_id"],),
        ).fetchall()
        d["aliases"] = [dict(a) for a in al_rows]
        d["alias_names"] = [str(a["alias_name"]) for a in al_rows]
        return d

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
            # 保留簽名紀錄上的冗餘 signer_name，僅清空失效之 person_id 外鍵
            conn.execute("UPDATE signature_signers SET person_id = '' WHERE person_id = ?", (pid,))
            cur = conn.execute("DELETE FROM persons WHERE person_id = ?", (pid,))
            return (cur.rowcount or 0) > 0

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
            conn.execute("DELETE FROM person_aliases WHERE person_id = ?", (aid,))
            conn.execute("DELETE FROM persons WHERE person_id = ?", (aid,))

        updated = self.upsert_person({
            "person_id": kid,
            "display_name": keep["display_name"],
            "roles": merged_roles,
            "affiliation": merged_aff,
            "links": merged_links,
            "note": merged_note,
            "aliases": aliases,
        })
        return {"ok": True, "merged_person": updated, "absorbed_person_id": aid}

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

    def suggest_person_drafts(
        self,
        sheet_state: Optional[Dict[str, Any]],
        circles: Optional[List[Dict[str, Any]]] = None,
        *,
        limit: int = 80,
    ) -> List[Dict[str, Any]]:
        """
        從書單（作者／繪師）與同人社團清單自動掃描「尚未建檔的創作人初稿建議」：
        嚴格遵守「只建議、不自動合併」，由使用者審閱勾選後才建立正式主檔！
        """
        existing_keys: set[str] = set()
        for p in self.list_persons():
            existing_keys.add(normalize_person_key(p["display_name"]))
            for a in p.get("alias_names") or []:
                existing_keys.add(normalize_person_key(a))

        buckets: Dict[str, Dict[str, Any]] = {}

        def _touch(raw_name: str, role: str, *, circle_name: str = "", link_map: Optional[Dict[str, str]] = None, is_book: bool = False):
            for nm in _clean_str_list(raw_name):
                nk = normalize_person_key(nm)
                if not nk or len(nk) < 1 or nk in existing_keys:
                    continue
                rec = buckets.setdefault(
                    nk,
                    {
                        "display_name": nm,
                        "roles": set(),
                        "circles": set(),
                        "book_count": 0,
                        "links": {},
                    },
                )
                rec["roles"].add(role)
                if circle_name:
                    rec["circles"].add(circle_name)
                if is_book:
                    rec["book_count"] += 1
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
                au = str(r.get("作者") or "").strip()
                ill = str(r.get("繪師") or "").strip()
                if au:
                    _touch(au, "作者", circle_name=cir, is_book=True)
                if ill:
                    _touch(ill, "繪師", circle_name=cir, is_book=True)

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
                _touch(str(a), "繪師", circle_name=cname, link_map=lmap, is_book=False)

        drafts = []
        for nk, rec in buckets.items():
            drafts.append({
                "key": nk,
                "display_name": rec["display_name"],
                "roles": sorted(rec["roles"]),
                "affiliation": " / ".join(sorted(rec["circles"])[:3]),
                "circles": sorted(rec["circles"]),
                "book_count": rec["book_count"],
                "links": rec["links"],
            })
        drafts.sort(key=lambda x: (-x["book_count"], -len(x["circles"]), x["display_name"].lower()))
        return drafts[: max(1, int(limit or 80))]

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
        return existing

    def convert_signed_books_to_signatures(self, sheet_state: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """將書庫中既有標記為「簽名書=是」之書籍一鍵匯入簽名收藏館並透過 linked_record_id 雙向連動（冪等防重）。"""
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
        for sec in ("purchased", "wishlist", "ebook_wishlist"):
            for r in (st.get(sec) or []):
                if not isinstance(r, dict):
                    continue
                if str(r.get("簽名書") or "").strip() != "是":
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

                self.upsert_signature({
                    "visibility": "public",
                    "item_title": title,
                    "item_type": "書籍",
                    "linked_record_id": rid,
                    "sign_style": "親筆簽名",
                    "acquired_at": str(r.get("購買日期") or r.get("出版日") or "")[:10],
                    "location": str(r.get("書櫃位置") or ""),
                    "condition": str(r.get("書況") or ""),
                    "note": str(r.get("備註") or ""),
                    "signers": signers,
                })
                if rid:
                    existing_linked.add(rid)
                created += 1

        return {"created": created, "skipped": skipped}
