"""路由依赖：从 app.state 取运行时对象。"""

from __future__ import annotations

import secrets
from typing import cast

from fastapi import Request

from gfc_agent.config import get_settings
from gfc_agent.errors import AppError, ErrorCode
from gfc_agent.services.event_bus import EventBus
from gfc_agent.services.turn_service import TurnRegistry
from gfc_agent.storage.db import Database, Db


def get_db(request: Request) -> Db:
    """真实连接池；数据库不可用时统一 500 + INTERNAL。"""
    database = request.app.state.db
    if not isinstance(database, Database):
        raise AppError(ErrorCode.INTERNAL, "数据库不可用")
    return cast(Db, database.pool)


def get_bus(request: Request) -> EventBus:
    return cast(EventBus, request.app.state.bus)


def get_turns(request: Request) -> TurnRegistry:
    return cast(TurnRegistry, request.app.state.turns)


def require_api_key(request: Request) -> None:
    """坐席接口鉴权：X-API-Key 必须与 GFC_API_KEY 一致。

    未配置时只在非生产环境放行：本地演示不该被密钥挡住，
    但「生产没配」必须启动即失败，而不是悄悄变成公开队列。
    """
    settings = get_settings()
    expected = settings.api_key
    provided = request.headers.get("X-API-Key")
    if not expected:
        if settings.env == "prod":
            raise AppError(ErrorCode.UNAUTHORIZED, "服务端未配置 API Key")
        return
    if provided is None or not secrets.compare_digest(provided, expected):
        raise AppError(ErrorCode.UNAUTHORIZED, "API Key 无效")
