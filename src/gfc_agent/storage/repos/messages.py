"""message 表仓储：幂等插入、读取、状态更新。"""

from __future__ import annotations

from typing import Any
from uuid import UUID

# import asyncpg
from gfc_agent.storage.db import Db
from gfc_agent.storage.models import MessageRow

# Db = asyncpg.Pool | asyncpg.Connection


def _to_row(record: Any) -> MessageRow:
    return MessageRow(
        id=record["id"],
        session_id=record["session_id"],
        seq=record["seq"],
        role=record["role"],
        content=record["content"],
        client_msg_id=record["client_msg_id"],
        status=record["status"],
        intent=record["intent"],
        citations=record["citations"],
        usage=record["usage"],
        latency_ms=record["latency_ms"],
        error_code=record["error_code"],
        created_at=record["created_at"],
    )


async def insert(
    db: Db,
    *,
    message_id: UUID,
    session_id: UUID,
    seq: int,
    role: str,
    content: str,
    client_msg_id: UUID | None = None,
    status: str = "done",
) -> tuple[MessageRow, bool]:
    """插入消息；client_msg_id 重复时返回已存在的那条，created=False。

    返回 (行, 是否新建)。调用方必须看这个布尔值：命中幂等时不能再生成回答，
    否则就是「同一条用户消息出现两个回答」。
    """
    record = await db.fetchrow(
        """
        INSERT INTO message (id, session_id, seq, role, content, client_msg_id, status)
        VALUES ($1, $2, $3, $4, $5, $6, $7)
        ON CONFLICT (session_id, client_msg_id) DO NOTHING
        RETURNING *
        """,
        message_id,
        session_id,
        seq,
        role,
        content,
        client_msg_id,
        status,
    )
    if record is not None:
        return _to_row(record), True

    if client_msg_id is None:
        raise RuntimeError("消息插入失败：seq 冲突且无 client_msg_id 可回查")

    existing = await db.fetchrow(
        "SELECT * FROM message WHERE session_id = $1 AND client_msg_id = $2",
        session_id,
        client_msg_id,
    )
    if existing is None:
        raise RuntimeError("消息插入失败：幂等冲突但回查不到原消息")
    return _to_row(existing), False


async def get(db: Db, message_id: UUID) -> MessageRow | None:
    record = await db.fetchrow("SELECT * FROM message WHERE id = $1", message_id)
    return None if record is None else _to_row(record)


async def list_recent(
    db: Db,
    session_id: UUID,
    *,
    limit: int = 50,
    before_seq: int | None = None,
) -> list[MessageRow]:
    records = await db.fetch(
        """
        SELECT * FROM message
         WHERE session_id = $1
           AND ($2::bigint IS NULL OR seq < $2)
         ORDER BY seq DESC
         LIMIT $3
        """,
        session_id,
        before_seq,
        limit,
    )
    return [_to_row(record) for record in records]


async def mark_status(
    db: Db,
    message_id: UUID,
    status: str,
    *,
    intent: str | None = None,
    latency_ms: int | None = None,
    error_code: str | None = None,
) -> None:
    await db.execute(
        """
        UPDATE message
           SET status = $2,
               intent = COALESCE($3, intent),
               latency_ms = COALESCE($4, latency_ms),
               error_code = $5
         WHERE id = $1
        """,
        message_id,
        status,
        intent,
        latency_ms,
        error_code,
    )


async def get_by_client_id(db: Db, session_id: UUID, client_msg_id: UUID) -> MessageRow | None:
    """幂等前置查询：命中就直接返回原消息，不消耗 seq。"""
    record = await db.fetchrow(
        "SELECT * FROM message WHERE session_id = $1 AND client_msg_id = $2",
        session_id,
        client_msg_id,
    )
    return None if record is None else _to_row(record)


async def get_by_seq(db: Db, session_id: UUID, seq: int) -> MessageRow | None:
    record = await db.fetchrow(
        "SELECT * FROM message WHERE session_id = $1 AND seq = $2", session_id, seq
    )
    return None if record is None else _to_row(record)


async def finish(
    db: Db,
    message_id: UUID,
    *,
    content: str,
    status: str = "done",
    latency_ms: int | None = None,
    error_code: str | None = None,
) -> None:
    """收尾：把流式累积的正文和终态一次写回。"""
    await db.execute(
        """
        UPDATE message
           SET content = $2,
               status = $3,
               latency_ms = $4,
               error_code = $5
         WHERE id = $1
        """,
        message_id,
        content,
        status,
        latency_ms,
        error_code,
    )
