"""handoff 表仓储：这张表本身就是人工队列。"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from gfc_agent.storage.db import Db
from gfc_agent.storage.models import HandoffRow


def _to_row(record: Any) -> HandoffRow:
    return HandoffRow(
        id=record["id"],
        session_id=record["session_id"],
        reason=record["reason"],
        priority=record["priority"],
        status=record["status"],
        assignee=record["assignee"],
        summary=record["summary"],
        created_at=record["created_at"],
        accepted_at=record["accepted_at"],
        resolved_at=record["resolved_at"],
    )


async def create(
    db: Db,
    *,
    session_id: UUID,
    reason: str,
    priority: int,
    summary: str | None = None,
) -> HandoffRow:
    """已在链路上的会话会被部分唯一索引挡住，用 ON CONFLICT 复用现有单。"""
    record = await db.fetchrow(
        """
        INSERT INTO handoff (session_id, reason, priority, summary)
        VALUES ($1, $2, $3, $4)
        ON CONFLICT (session_id) WHERE status IN ('queued', 'accepted')
        DO UPDATE SET summary = COALESCE(EXCLUDED.summary, handoff.summary)
        RETURNING *
        """,
        session_id,
        reason,
        priority,
        summary,
    )
    return _to_row(record)


async def get(db: Db, handoff_id: UUID) -> HandoffRow | None:
    record = await db.fetchrow("SELECT * FROM handoff WHERE id = $1", handoff_id)
    return None if record is None else _to_row(record)


async def list_queued(db: Db, *, limit: int = 50) -> list[HandoffRow]:
    records = await db.fetch(
        """
        SELECT * FROM handoff
        WHERE status = 'queued'
        ORDER BY priority, created_at
        LIMIT $1
        """,
        limit,
    )
    return [_to_row(record) for record in records]


async def list_by_status(db: Db, status: str, *, limit: int = 50) -> list[HandoffRow]:
    """坐席界面按状态筛：queued 是待接队列，accepted 是进行中。

    排序规则对 queued 有意义（优先级 + 等待时长），其余状态沿用同一顺序，不额外分支。
    """
    records = await db.fetch(
        """
        SELECT * FROM handoff
        WHERE status = $1
        ORDER BY priority, created_at
        LIMIT $2
        """,
        status,
        limit,
    )
    return [_to_row(record) for record in records]


async def claim_next(db: Db, *, assignee: str) -> HandoffRow | None:
    """坐席「拉下一单」：原子抢占，两个坐席不会拿到同一单。"""
    record = await db.fetchrow(
        """
        UPDATE handoff
        SET status = 'accepted', assignee = $1, accepted_at = now()
        WHERE id = (
            SELECT id FROM handoff
            WHERE status = 'queued'
            ORDER BY priority, created_at
            LIMIT 1
            FOR UPDATE SKIP LOCKED
        )
        RETURNING *
        """,
        assignee,
    )
    return None if record is None else _to_row(record)


async def accept(db: Db, handoff_id: UUID, *, assignee: str) -> HandoffRow | None:
    """按 id 接单：状态不是 queued 时返回 None（别人已接走）。"""
    record = await db.fetchrow(
        """
        UPDATE handoff
        SET status = 'accepted', assignee = $2, accepted_at = now()
        WHERE id = $1 AND status = 'queued'
        RETURNING *
        """,
        handoff_id,
        assignee,
    )
    return None if record is None else _to_row(record)


async def resolve(db: Db, handoff_id: UUID, *, summary: str | None = None) -> HandoffRow | None:
    record = await db.fetchrow(
        """
        UPDATE handoff
        SET status = 'resolved', resolved_at = now(),
            summary = COALESCE($2, summary)
        WHERE id = $1 AND status IN ('queued', 'accepted')
        RETURNING *
        """,
        handoff_id,
        summary,
    )
    return None if record is None else _to_row(record)


async def mark_timeout(db: Db, handoff_id: UUID) -> HandoffRow | None:
    """worker 专用：只有仍在 queued 的单才能被标超时（已被接走就跳过）。"""
    record = await db.fetchrow(
        """
        UPDATE handoff SET status = 'timeout'
        WHERE id = $1 AND status = 'queued'
        RETURNING *
        """,
        handoff_id,
    )
    return None if record is None else _to_row(record)


async def list_expired(db: Db, *, timeout_s: int, limit: int = 50) -> list[HandoffRow]:
    """worker 用：排队超过 timeout_s 还没人接的单。"""
    records = await db.fetch(
        """
        SELECT * FROM handoff
        WHERE status = 'queued'
          AND created_at < now() - make_interval(secs => $1::int)
        ORDER BY priority, created_at
        LIMIT $2
        """,
        timeout_s,
        limit,
    )
    return [_to_row(record) for record in records]


async def count_queued(db: Db) -> int:
    value = await db.fetchval("SELECT count(*) FROM handoff WHERE status = 'queued'")
    return int(value or 0)
