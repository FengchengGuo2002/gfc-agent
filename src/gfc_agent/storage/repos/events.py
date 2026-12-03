"""message_event 表仓储：事件追加与按 id 重放。"""

from __future__ import annotations

from typing import Any
from uuid import UUID

# import asyncpg
from gfc_agent.storage.db import Db
from gfc_agent.storage.models import MessageEventRow

# Db = asyncpg.Pool | asyncpg.Connection


def _to_row(record: Any) -> MessageEventRow:
    return MessageEventRow(
        id=record["id"],
        session_id=record["session_id"],
        message_id=record["message_id"],
        event_type=record["event_type"],
        payload=record["payload"],
        created_at=record["created_at"],
    )


async def append(
    db: Db,
    *,
    session_id: UUID,
    message_id: UUID,
    event_type: str,
    payload: dict[str, Any],
) -> MessageEventRow:
    record = await db.fetchrow(
        """
        INSERT INTO message_event (session_id, message_id, event_type, payload)
        VALUES ($1, $2, $3, $4)
        RETURNING *
        """,
        session_id,
        message_id,
        event_type,
        payload,
    )
    return _to_row(record)


async def list_after(
    db: Db,
    session_id: UUID,
    *,
    after_id: int = 0,
    limit: int = 500,
) -> list[MessageEventRow]:
    """按 id 单调递增取事件；after_id 就是客户端游标。"""
    records = await db.fetch(
        """
        SELECT * FROM message_event
         WHERE session_id = $1 AND id > $2
         ORDER BY id
         LIMIT $3
        """,
        session_id,
        after_id,
        limit,
    )
    return [_to_row(record) for record in records]


async def max_id(db: Db, session_id: UUID) -> int:
    value = await db.fetchval(
        "SELECT COALESCE(MAX(id), 0) FROM message_event WHERE session_id = $1",
        session_id,
    )
    return int(value)


async def first_id_for_message(db: Db, message_id: UUID) -> int | None:
    value = await db.fetchval(
        "SELECT MIN(id) FROM message_event WHERE message_id = $1",
        message_id,
    )
    return None if value is None else int(value)
