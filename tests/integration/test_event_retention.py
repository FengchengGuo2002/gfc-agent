"""P7 事件保留：过期事件被删、新鲜事件保留。"""

from __future__ import annotations

from uuid import UUID, uuid4

import asyncpg
import pytest

from gfc_agent.config import get_settings
from gfc_agent.services import event_retention
from gfc_agent.storage.db import Db
from gfc_agent.storage.models import SessionRow

pytestmark = pytest.mark.integration


async def _probe_message(db: Db, session_id: UUID) -> UUID:
    """事件必须挂在一条消息上（message_id NOT NULL + FK），先造一条探针消息。"""
    await db.execute(
        """
        INSERT INTO message (id, session_id, seq, role, content)
        VALUES ($1, $2, 1, 'system', 'retention probe')
        ON CONFLICT (session_id, seq) DO NOTHING
        """,
        uuid4(),
        session_id,
    )
    message_id = await db.fetchval(
        "SELECT id FROM message WHERE session_id = $1 ORDER BY seq LIMIT 1",
        session_id,
    )
    assert message_id is not None
    return UUID(str(message_id))


async def _insert_event(db: Db, session_id: UUID, message_id: UUID, *, days_old: int) -> int:
    event_id = await db.fetchval(
        """
        INSERT INTO message_event (session_id, message_id, event_type, payload, created_at)
        VALUES ($1, $2, 'done', '{}'::jsonb, now() - make_interval(days => $3::int))
        RETURNING id
        """,
        session_id,
        message_id,
        days_old,
    )
    return int(event_id)


async def test_purge_deletes_only_expired(db: Db, session: SessionRow, pool: asyncpg.Pool) -> None:
    settings = get_settings()
    message_id = await _probe_message(db, session.id)
    old_id = await _insert_event(
        db, session.id, message_id, days_old=settings.event_retention_days + 1
    )
    fresh_id = await _insert_event(db, session.id, message_id, days_old=0)

    deleted = await event_retention.purge_once(db, settings)

    assert deleted >= 1
    remaining = await db.fetch(
        "SELECT id FROM message_event WHERE id = ANY($1::bigint[])",
        [old_id, fresh_id],
    )
    ids = {int(row["id"]) for row in remaining}
    assert old_id not in ids
    assert fresh_id in ids


async def test_purge_noop_when_nothing_expired(
    db: Db, session: SessionRow, pool: asyncpg.Pool
) -> None:
    settings = get_settings().model_copy(update={"event_retention_days": 3650})
    assert await event_retention.purge_once(db, settings) == 0
