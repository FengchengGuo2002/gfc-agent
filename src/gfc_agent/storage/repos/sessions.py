"""session 表仓储：创建、读取、关闭、原子分配消息序号。"""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

# import asyncpg
from gfc_agent.storage.db import Db
from gfc_agent.storage.models import SessionRow

# Db = asyncpg.Pool | asyncpg.Connection


def _to_row(record: Any) -> SessionRow:
    return SessionRow(
        id=record["id"],
        tenant_id=record["tenant_id"],
        channel=record["channel"],
        user_ref=record["user_ref"],
        status=record["status"],
        last_seq=record["last_seq"],
        verified_order_no=record["verified_order_no"],
        verified_until=record["verified_until"],
        summary=record["summary"],
        satisfaction=record["satisfaction"],
        meta=record["meta"],
        created_at=record["created_at"],
        updated_at=record["updated_at"],
        closed_at=record["closed_at"],
    )


async def create(
    db: Db,
    *,
    channel: str,
    tenant_id: str = "default",
    user_ref: str | None = None,
    session_id: UUID | None = None,
) -> SessionRow:
    record = await db.fetchrow(
        """
        INSERT INTO session (id, tenant_id, channel, user_ref)
        VALUES ($1, $2, $3, $4)
        RETURNING *
        """,
        session_id or uuid4(),
        tenant_id,
        channel,
        user_ref,
    )
    return _to_row(record)


async def get(db: Db, session_id: UUID) -> SessionRow | None:
    record = await db.fetchrow("SELECT * FROM session WHERE id = $1", session_id)
    return None if record is None else _to_row(record)


async def alloc_seq(db: Db, session_id: UUID) -> int | None:
    """原子分配会话内消息序号。

    UPDATE自动加行级排他锁,
    id=session_id且会话没有关闭候分配一个seq号,
    seq+1,
    更新时间戳.

    单条 UPDATE 完成「读-加-写」，并发同会话不会拿到重复 seq。
    返回 None 表示会话不存在或已关闭，由上层区分对应错误码。
    """
    value = await db.fetchval(
        """
        UPDATE session
           SET last_seq = last_seq + 1,
               updated_at = now()
         WHERE id = $1 AND status <> 'closed'
        RETURNING last_seq
        """,
        session_id,
    )
    return None if value is None else int(value)


async def close(db: Db, session_id: UUID) -> SessionRow | None:
    record = await db.fetchrow(
        """
        UPDATE session
           SET status = 'closed',
               closed_at = now(),
               updated_at = now()
         WHERE id = $1 AND status <> 'closed'
        RETURNING *
        """,
        session_id,
    )
    return None if record is None else _to_row(record)


async def set_verified(
    db: Db, session_id: UUID, *, order_no: str, ttl_min: int
) -> SessionRow | None:
    """核验成功：写入订单号与过期时间（滑动窗口由调用方按 ttl 计算）。"""
    record = await db.fetchrow(
        """
        UPDATE session
           SET verified_order_no = $2,
               verified_until = now() + make_interval(mins => $3),
               updated_at = now()
         WHERE id = $1 AND status <> 'closed'
        RETURNING *
        """,
        session_id,
        order_no,
        ttl_min,
    )
    return None if record is None else _to_row(record)


async def clear_verified(db: Db, session_id: UUID) -> None:
    """换订单或核验过期时清空，避免残留旧订单的授权。"""
    await db.execute(
        """
        UPDATE session
           SET verified_order_no = NULL,
               verified_until = NULL,
               updated_at = now()
         WHERE id = $1
        """,
        session_id,
    )
