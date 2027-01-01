"""BookTracker 統一規則引擎門面（RuleEngine — Single Source of Truth）。"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, Optional

from core.rules import affix, category, creators, doujin, identity, routing, series, themes, title


class RuleEngine:
    """
    統一對內 Python 規則介面與對外 JSON Manifest 產生器：
    - 前端、瀏覽器擴充套件（common.js）與 GAS 手機端統一透過 export_manifest() 同步規則，
      徹底消除跨語言重複手寫正則與常數不一致問題。
    """

    title = title
    series = series
    identity = identity
    routing = routing
    doujin = doujin
    creators = creators
    category = category
    affix = affix
    themes = themes

    @classmethod
    def export_manifest(cls, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        c = cfg or {}
        phys_pubs, ebook_pubs, def_target = routing.extract_routing_config(c)
        body: Dict[str, Any] = {
            "schema": "booktracker_rules_manifest_v1",
            "routing": {
                "physical_publishers": phys_pubs,
                "ebook_publishers": ebook_pubs,
                "default_target_sheet": def_target,
                "auto_inherit_series_target": bool(c.get("auto_inherit_series_target", True)),
            },
            "doujin": doujin.export_doujin_rules(c),
            "creators": creators.export_creators_rules(),
            "series": series.export_series_rules(),
            "category": category.export_category_rules(c),
            "affix": affix.export_affix_rules(c),
            "book_flags": title.export_book_flag_rules(),
            "note_tags": title.export_note_tag_rules(),
            "themes": themes.export_theme_rules(),
        }
        digest = hashlib.sha256(
            json.dumps(body, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()[:12]
        body["manifest_hash"] = digest
        return body

    @classmethod
    def evaluate(
        cls,
        payload: Dict[str, Any],
        cfg: Optional[Dict[str, Any]] = None,
        history_targets: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """統一試算單筆書籍／同人資訊之解析、外傳判定、商業社判定、創作者分流與實體／電子分流。"""
        raw_title = str(payload.get("title") or "").strip()
        raw_pub = str(payload.get("publisher") or "").strip()
        raw_circle = str(payload.get("circle") or payload.get("circle_name") or "").strip()
        raw_author = str(payload.get("author") or "").strip()
        raw_ill = str(payload.get("illustrator") or "").strip()
        comm_ov = list((cfg or {}).get("commercial_imprint_overrides") or [])

        t_info = title.evaluate_title(raw_title, raw_pub)
        clean_cir = doujin.clean_circle_name(raw_circle)
        is_comm_imprint = bool(clean_cir and doujin.is_commercial_imprint_name(clean_cir, comm_ov))
        is_doujin = bool(clean_cir) and not is_comm_imprint
        rel_code, rel_label = series.detect_relation_type(raw_title)
        au, ill, creator_reason = creators.classify_book_creators(
            raw_author,
            raw_ill,
            is_doujin=is_doujin,
            title=raw_title,
            note=str(payload.get("note") or ""),
            edition=str(payload.get("edition") or t_info["edition"]),
        )
        tgt, tgt_src = routing.resolve_book_target(
            cfg,
            t_info["publisher"] or (clean_cir if is_comm_imprint else ""),
            title=raw_title,
            series_name=t_info["series_name"],
            series_key=t_info["series_key"],
            history_targets=history_targets,
        )
        fps = identity.extract_source_fingerprints(payload)
        return {
            "title": t_info,
            "relation_type": rel_code,
            "relation_label": rel_label,
            "is_spinoff": rel_code != "main",
            "circle_clean": "" if is_comm_imprint else clean_cir,
            "is_commercial_imprint": is_comm_imprint,
            "is_doujin": is_doujin,
            "author": au,
            "illustrator": ill,
            "creator_reason": creator_reason,
            "target_sheet": tgt,
            "target_source": tgt_src,
            "fingerprints": [{"source_type": s, "source_key": k} for s, k in fps],
        }


__all__ = ["RuleEngine"]
