"""转人工队列：入队幂等、并发抢占、工单唯一。"""

from __future__ import annotations

import uuid

import asyncpg
import pytest

from gfc_agent.config import get_settings
from gfc_agent.services import handoff_service
from gfc_agent.storage.db import Db
from gfc_agent.storage.models import SessionRow
from gfc_agent.storage.repos import handoffs, tickets

pytestmark = pytest.mark.integration


async def test_enqueue_is_idempotent_per_session(db: Db, session: SessionRow) -> None:
    first = await handoff_service.enqueue(
        db, session_id=session.id, reason="我要投诉", settings=get_settings()
    )
    second = await handoff_service.enqueue(
        db, session_id=session.id, reason="我要投诉", settings=get_settings()
    )
    assert first.id == second.id
    assert first.priority == 1
    assert first.status == "queued"


async def test_priority_orders_queue(db: Db, session: SessionRow, pool: asyncpg.Pool) -> None:
    from gfc_agent.services import session_service

    other = await session_service.create(pool, channel="web")
    low = await handoff_service.enqueue(
        db, session_id=other.id, reason="随便", settings=get_settings()
    )
    high = await handoff_service.enqueue(
        db, session_id=session.id, reason="我要投诉", settings=get_settings()
    )

    rows = await handoffs.list_queued(db)
    ids = [row.id for row in rows]
    assert ids.index(high.id) < ids.index(low.id)


async def test_accept_is_exclusive(db: Db, session: SessionRow) -> None:
    row = await handoff_service.enqueue(
        db, session_id=session.id, reason="转人工", settings=get_settings()
    )
    accepted = await handoff_service.accept(db, row.id, assignee="seat-1")
    assert accepted.status == "accepted"

    from gfc_agent.errors import AppError, ErrorCode

    with pytest.raises(AppError) as exc:
        await handoff_service.accept(db, row.id, assignee="seat-2")
    assert exc.value.code is ErrorCode.HANDOFF_ALREADY_TAKEN


async def test_ticket_is_unique_per_handoff(db: Db, session: SessionRow) -> None:
    row = await handoff_service.enqueue(
        db, session_id=session.id, reason="转人工", settings=get_settings()
    )
    # 用完整 uuid 片段而不是 4 位随机数：ticket_no 是全局唯一约束，
    # 4 位随机在跨天累积的库上会撞（2026-12-03 实测撞过 T202612027064）
    ticket_no = f"T-TEST-{uuid.uuid4().hex[:12]}"
    first = await tickets.create_for_handoff(
        db, handoff_id=row.id, session_id=session.id, ticket_no=ticket_no, title="超时未接单"
    )
    second = await tickets.create_for_handoff(
        db, handoff_id=row.id, session_id=session.id, ticket_no=ticket_no, title="超时未接单"
    )
    assert first is not None
    assert second is None
