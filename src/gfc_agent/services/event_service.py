"""事件服务：先落库、再广播；重放直接查库。"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from gfc_agent.services.event_bus import EventBus
from gfc_agent.storage.db import Db
from gfc_agent.storage.models import MessageEventRow
from gfc_agent.storage.repos import events

REPLAY_BATCH = 500


async def emit(
    db: Db,
    bus: EventBus,
    *,
    session_id: UUID,
    message_id: UUID,
    event_type: str,
    payload: dict[str, Any],
) -> MessageEventRow:
    """写库成功之后才广播：客户端最多晚点收到，绝不会收到库里没有的事件。"""
    row = await events.append(
        db,
        session_id=session_id,
        message_id=message_id,
        event_type=event_type,
        payload=payload,
    )
    bus.publish(row)
    return row


async def replay(
    db: Db,
    session_id: UUID,
    *,
    after_id: int,
    limit: int = REPLAY_BATCH,
) -> list[MessageEventRow]:
    return await events.list_after(db, session_id, after_id=after_id, limit=limit)
