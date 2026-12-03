"""ticket 表仓储：转人工超时后落成工单。"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from gfc_agent.storage.db import Db
from gfc_agent.storage.models import TicketRow


def _to_row(record: Any) -> TicketRow:
    return TicketRow(
        id=record["id"],
        ticket_no=record["ticket_no"],
        session_id=record["session_id"],
        handoff_id=record["handoff_id"],
        title=record["title"],
        status=record["status"],
        created_at=record["created_at"],
        updated_at=record["updated_at"],
    )


async def create_for_handoff(
    db: Db,
    *,
    handoff_id: UUID,
    session_id: UUID,
    ticket_no: str,
    title: str,
) -> TicketRow | None:
    """handoff_id UNIQUE：重复扫描同一单只会成功一次，返回 None 表示已建过。"""
    record = await db.fetchrow(
        """
        INSERT INTO ticket (ticket_no, session_id, handoff_id, title)
        VALUES ($1, $2, $3, $4)
        ON CONFLICT (handoff_id) DO NOTHING
        RETURNING *
        """,
        ticket_no,
        session_id,
        handoff_id,
        title,
    )
    return None if record is None else _to_row(record)


async def get(db: Db, ticket_id: UUID) -> TicketRow | None:
    record = await db.fetchrow("SELECT * FROM ticket WHERE id = $1", ticket_id)
    return None if record is None else _to_row(record)


async def get_by_handoff(db: Db, handoff_id: UUID) -> TicketRow | None:
    record = await db.fetchrow("SELECT * FROM ticket WHERE handoff_id = $1", handoff_id)
    return None if record is None else _to_row(record)
