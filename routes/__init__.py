"""
BookTracker Flask Blueprints 統一註冊入口（routes/__init__.py，v4.14.0）。
提供各領域模組清晰的路由邊界，並透過 app.config["BT_CTX"] 共享核心服務（logger、sync_engine、job_manager 等）。
"""

from __future__ import annotations

from typing import Any, Dict

from flask import Flask

from routes.backup import bp as backup_bp
from routes.collection import bp as collection_bp
from routes.jobs import bp as jobs_bp
from routes.logs import bp as logs_bp
from routes.lookup import bp as lookup_bp
from routes.media import bp as media_bp
from routes.rollback import bp as rollback_bp
from routes.rules import bp as rules_bp
from routes.series import bp as series_bp
from routes.telegram import bp as telegram_bp


def register_blueprints(app: Flask, ctx: Dict[str, Any]) -> None:
    """註冊所有領域 Blueprint，並注入共用執行期服務上下文。"""
    app.config["BT_CTX"] = ctx
    for blueprint in (logs_bp, rules_bp, jobs_bp, lookup_bp, media_bp, backup_bp, series_bp, collection_bp, rollback_bp, telegram_bp):
        app.register_blueprint(blueprint)


__all__ = ["register_blueprints"]
