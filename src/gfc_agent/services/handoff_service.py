"""转人工：入队、接单、解决。坐席分配不在这里，这里只管队列状态。"""

from __future__ import annotations

from uuid import UUID, uuid4

import structlog

from gfc_agent.config import Settings
from gfc_agent.domain import policy
from gfc_agent.errors import AppError, ErrorCode
from gfc_agent.services import audit_service, event_service
from gfc_agent.services.event_bus import EventBus
from gfc_agent.storage.db import Db
from gfc_agent.storage.models import HandoffRow, MessageRow
from gfc_agent.storage.repos import handoffs
from gfc_agent.storage.repos import messages as message_repo
from gfc_agent.storage.repos import sessions as session_repo

logger = structlog.get_logger(__name__)


async def enqueue(
    db: Db,
    *,
    session_id: UUID,
    reason: str,
    settings: Settings,
    summary: str | None = None,
    ip: str | None = None,
) -> HandoffRow:
    queued = await handoffs.count_queued(db)
    if queued >= settings.handoff_max_queue:
        raise AppError(
            ErrorCode.RATE_LIMITED,
            "客服繁忙，排队人数已满，请稍后再试",
            details={"queue_size": queued},
        )

    rule = policy.match_rule(reason)
    row = await handoffs.create(
        db, session_id=session_id, reason=rule.code, priority=rule.priority, summary=summary
    )
    await audit_service.record(
        db,
        actor="agent",
        action="handoff.enqueue",
        session_id=session_id,
        detail={"handoff_id": str(row.id), "reason": rule.code, "priority": rule.priority},
        ip=ip,
    )
    logger.info("handoff_enqueued", handoff_id=str(row.id), priority=rule.priority)
    return row


async def accept(db: Db, handoff_id: UUID, *, assignee: str) -> HandoffRow:
    row = await handoffs.accept(db, handoff_id, assignee=assignee)
    if row is None:
        raise AppError(ErrorCode.HANDOFF_ALREADY_TAKEN, "这一单已被其他坐席接走")
    await audit_service.record(
        db,
        actor=assignee,
        action="handoff.accept",
        session_id=row.session_id,
        detail={"handoff_id": str(row.id)},
    )
    return row


async def resolve(
    db: Db, handoff_id: UUID, *, assignee: str, summary: str | None = None
) -> HandoffRow:
    row = await handoffs.resolve(db, handoff_id, summary=summary)
    if row is None:
        raise AppError(ErrorCode.HANDOFF_ALREADY_TAKEN, "这一单已结束或不存在")
    await audit_service.record(
        db,
        actor=assignee,
        action="handoff.resolve",
        session_id=row.session_id,
        detail={"handoff_id": str(row.id)},
    )
    return row


async def post_seat_message(
    db: Db,
    bus: EventBus,
    *,
    handoff_id: UUID,
    assignee: str,
    content: str,
) -> MessageRow:
    """坐席发言：直接以 assistant 身份落库，并通过事件通道推给用户。"""
    row = await handoffs.get(db, handoff_id)
    if row is None:
        raise AppError(ErrorCode.SESSION_NOT_FOUND, "工单不存在")
    if row.status not in ("queued", "accepted"):
        raise AppError(ErrorCode.HANDOFF_ALREADY_TAKEN, "该会话已结束人工服务")
    if row.assignee is not None and row.assignee != assignee:
        raise AppError(ErrorCode.HANDOFF_ALREADY_TAKEN, "该单已由其他坐席处理")

    seq = await session_repo.alloc_seq(db, row.session_id)
    if seq is None:
        raise AppError(ErrorCode.SESSION_CLOSED, "会话已关闭")

    message, _created = await message_repo.insert(  # _created 用不到，直接丢掉
        db,
        message_id=uuid4(),
        session_id=row.session_id,
        seq=seq,
        role="assistant",
        content=content,
        status="done",
    )
    await event_service.emit(
        db,
        bus,
        session_id=row.session_id,
        message_id=message.id,
        event_type="handoff_message",
        payload={"assignee": assignee, "text": content},
    )
    await audit_service.record(
        db,
        actor=assignee,
        action="handoff.message",
        session_id=row.session_id,
        detail={"handoff_id": str(row.id), "seq": seq},
    )
    return message
