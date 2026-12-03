"""会话服务：把仓储的空结果翻译成业务错误码。"""

from __future__ import annotations

from uuid import UUID

from gfc_agent.errors import AppError, ErrorCode
from gfc_agent.storage.db import Db
from gfc_agent.storage.models import SessionRow
from gfc_agent.storage.repos import sessions


async def create(db: Db, *, channel: str, user_ref: str | None = None) -> SessionRow:
    return await sessions.create(db, channel=channel, user_ref=user_ref)


async def get(db: Db, session_id: UUID) -> SessionRow:
    row = await sessions.get(db, session_id)
    if row is None:
        raise AppError(ErrorCode.SESSION_NOT_FOUND, "会话不存在")
    return row


async def close(db: Db, session_id: UUID) -> SessionRow:
    """关闭会话；已关闭时也返回当前状态，保证接口幂等。"""
    row = await sessions.close(db, session_id)
    if row is not None:
        return row
    existing = await sessions.get(db, session_id)
    if existing is None:
        raise AppError(ErrorCode.SESSION_NOT_FOUND, "会话不存在")
    return existing
