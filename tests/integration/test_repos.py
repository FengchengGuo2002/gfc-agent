"""仓储层集成测试。"""

from __future__ import annotations

import uuid
from uuid import UUID

import asyncpg
import pytest

from gfc_agent.storage.repos import events, messages, sessions

pytestmark = pytest.mark.integration


async def test_create_and_get(pool: asyncpg.Pool, session_id: UUID) -> None:
    row = await sessions.get(pool, session_id)
    assert row is not None
    assert row.status == "active"
    assert row.last_seq == 0
    assert row.meta == {}


async def test_alloc_seq_is_monotonic(pool: asyncpg.Pool, session_id: UUID) -> None:
    first = await sessions.alloc_seq(pool, session_id)
    second = await sessions.alloc_seq(pool, session_id)
    assert (first, second) == (1, 2)
    row = await sessions.get(pool, session_id)
    assert row is not None
    assert row.last_seq == 2


async def test_alloc_seq_none_after_close(pool: asyncpg.Pool, session_id: UUID) -> None:
    closed = await sessions.close(pool, session_id)
    assert closed is not None
    assert closed.status == "closed"
    assert await sessions.alloc_seq(pool, session_id) is None
    assert await sessions.close(pool, session_id) is None


async def test_message_insert_is_idempotent(pool: asyncpg.Pool, session_id: UUID) -> None:
    client_msg_id = uuid.uuid4()
    seq = await sessions.alloc_seq(pool, session_id)
    assert seq is not None

    first, created = await messages.insert(
        pool,
        message_id=uuid.uuid4(),
        session_id=session_id,
        seq=seq,
        role="user",
        content="我的订单到哪了",
        client_msg_id=client_msg_id,
    )
    assert created is True

    second, created_again = await messages.insert(
        pool,
        message_id=uuid.uuid4(),
        session_id=session_id,
        seq=seq,
        role="user",
        content="我的订单到哪了",
        client_msg_id=client_msg_id,
    )
    assert created_again is False
    assert second.id == first.id


async def test_list_recent_order(pool: asyncpg.Pool, session_id: UUID) -> None:
    for content in ("第一条", "第二条", "第三条"):
        seq = await sessions.alloc_seq(pool, session_id)
        assert seq is not None
        await messages.insert(
            pool,
            message_id=uuid.uuid4(),
            session_id=session_id,
            seq=seq,
            role="user",
            content=content,
        )

    rows = await messages.list_recent(pool, session_id)
    assert [row.content for row in rows] == ["第三条", "第二条", "第一条"]

    page = await messages.list_recent(pool, session_id, limit=2, before_seq=3)
    assert [row.content for row in page] == ["第二条", "第一条"]


async def test_event_append_and_replay(pool: asyncpg.Pool, session_id: UUID) -> None:
    seq = await sessions.alloc_seq(pool, session_id)
    assert seq is not None
    message, _ = await messages.insert(
        pool,
        message_id=uuid.uuid4(),
        session_id=session_id,
        seq=seq,
        role="user",
        content="hello",
    )

    ack = await events.append(
        pool,
        session_id=session_id,
        message_id=message.id,
        event_type="ack",
        payload={"message_id": str(message.id), "seq": seq},
    )
    delta = await events.append(
        pool,
        session_id=session_id,
        message_id=message.id,
        event_type="delta",
        payload={"text": "你好"},
    )
    assert delta.id > ack.id

    all_events = await events.list_after(pool, session_id)
    assert [event.event_type for event in all_events] == ["ack", "delta"]
    assert all_events[0].payload["seq"] == seq
    assert all_events[0].payload["message_id"] == str(message.id)

    tail = await events.list_after(pool, session_id, after_id=ack.id)
    assert [event.event_type for event in tail] == ["delta"]

    assert await events.max_id(pool, session_id) == delta.id
    assert await events.first_id_for_message(pool, message.id) == ack.id


async def test_cascade_delete(pool: asyncpg.Pool, session_id: UUID) -> None:
    seq = await sessions.alloc_seq(pool, session_id)
    assert seq is not None
    message, _ = await messages.insert(
        pool,
        message_id=uuid.uuid4(),
        session_id=session_id,
        seq=seq,
        role="user",
        content="bye",
    )
    await events.append(
        pool,
        session_id=session_id,
        message_id=message.id,
        event_type="done",
        payload={},
    )

    await pool.execute("DELETE FROM session WHERE id = $1", session_id)
    assert await messages.get(pool, message.id) is None
    assert (
        await pool.fetchval("SELECT COUNT(*) FROM message_event WHERE session_id = $1", session_id)
        == 0
    )
