"""超时扫描：排队超过 GFC_HANDOFF_TIMEOUT_S 仍无人接的单落成工单。

一个 tick 的顺序是刚性的：**先建单，再改状态**。
反过来会出现「handoff 已 timeout、ticket 没建」的窗口，进程此时崩掉这单就永久消失；
ticket.handoff_id 的唯一约束让重复扫描只成功一次，所以先建单是幂等安全的。
"""

from __future__ import annotations

import asyncio
import secrets
from datetime import UTC, datetime

import asyncpg
import structlog

from gfc_agent.config import Settings
from gfc_agent.observability import metrics
from gfc_agent.services import audit_service
from gfc_agent.storage.db import Db
from gfc_agent.storage.models import HandoffRow, TicketRow
from gfc_agent.storage.repos import handoffs, tickets

logger = structlog.get_logger(__name__)

TICKET_NO_ATTEMPTS = 3


def _new_ticket_no(now: datetime) -> str:
    """T + 日期 + 4 位随机数：够用且不依赖序列，撞号时由唯一索引兜住并重试。"""
    return f"T{now:%Y%m%d}{secrets.randbelow(10_000):04d}"


async def _ensure_ticket(db: Db, row: HandoffRow) -> TicketRow | None:
    existing = await tickets.get_by_handoff(db, row.id)
    if existing is not None:
        return existing
    now = datetime.now(UTC)
    for _ in range(TICKET_NO_ATTEMPTS):
        try:
            ticket = await tickets.create_for_handoff(
                db,
                handoff_id=row.id,
                session_id=row.session_id,
                ticket_no=_new_ticket_no(now),
                title=f"转人工超时未接单（{row.reason}）",
            )
        except asyncpg.UniqueViolationError:
            continue
        if ticket is not None:
            metrics.inc("handoff_timeout_total")
            return ticket
        # 并发下另一条路径已建单（ON CONFLICT DO NOTHING 返回 None），不重试也不计数
        return await tickets.get_by_handoff(db, row.id)
    logger.error("ticket_no_collision", handoff_id=str(row.id))
    return None


async def sweep_once(db: Db, settings: Settings) -> int:
    """扫一轮，返回本轮新建的工单数。测试直接调它，不必等 5 秒。"""
    expired = await handoffs.list_expired(db, timeout_s=settings.handoff_timeout_s)
    created = 0
    for row in expired:
        ticket = await _ensure_ticket(db, row)
        if ticket is None:
            continue
        await handoffs.mark_timeout(db, row.id)
        await audit_service.record(
            db,
            actor="system",
            action="handoff.timeout",
            session_id=row.session_id,
            detail={"handoff_id": str(row.id), "ticket_id": str(ticket.id)},
        )
        created += 1
        logger.info(
            "handoff_timed_out",
            handoff_id=str(row.id),
            ticket_no=ticket.ticket_no,
        )
    return created


async def run_forever(db: Db, settings: Settings) -> None:
    logger.info(
        "handoff_worker_started",
        timeout_s=settings.handoff_timeout_s,
        poll_s=settings.handoff_poll_s,
    )
    while True:
        try:
            await sweep_once(db, settings)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("handoff_sweep_failed")
        await asyncio.sleep(settings.handoff_poll_s)
