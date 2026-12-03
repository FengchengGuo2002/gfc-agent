"""单轮回答：跑 Runtime → route/citation → 分片 delta → done。

三条硬规则（P2 起不变）：
- 同会话同一时刻只允许一轮在跑（SESSION_BUSY）；
- 每个事件先落库、再广播；
- 任何异常都要落 error 事件并把消息标 failed，不能静默消失（历史 BUG-002）。
"""

from __future__ import annotations

import asyncio
import time
from uuid import UUID

import structlog

from gfc_agent.agent import prompts
from gfc_agent.agent.runtime import Runtime
from gfc_agent.config import Settings, get_settings
from gfc_agent.errors import AppError, ErrorCode
from gfc_agent.llm.budget import Budget
from gfc_agent.services import event_service, handoff_service, message_service
from gfc_agent.services.event_bus import EventBus
from gfc_agent.storage.db import Db
from gfc_agent.storage.models import MessageRow
from gfc_agent.storage.repos import handoffs

logger = structlog.get_logger(__name__)

CHUNK_SIZE = 4
CHUNK_INTERVAL_S = 0.02


class TurnRegistry:
    """记录哪些会话正在生成回答；只对当前进程有效（多实例部署时换 Redis 锁）。"""

    def __init__(self) -> None:
        self._busy: set[UUID] = set()

    def try_acquire(self, session_id: UUID) -> bool:
        if session_id in self._busy:
            return False
        self._busy.add(session_id)
        return True

    def release(self, session_id: UUID) -> None:
        self._busy.discard(session_id)


async def run_turn(
    db: Db,
    bus: EventBus,
    *,
    runtime: Runtime,
    registry: TurnRegistry,
    session_id: UUID,
    reply: MessageRow,
    user_text: str,
) -> None:
    settings = get_settings()
    started = time.monotonic()
    answer = ""
    try:
        history = await message_service.history(
            db, session_id, before_seq=reply.seq, user_text=user_text
        )
        result = await runtime.run(
            session_id=str(session_id),
            user_text=user_text,
            history=history,
            budget=Budget(limit=settings.turn_token_budget),
        )
        if result.route == "complaint":
            payload, text = await _escalate(
                db, session_id=session_id, user_text=user_text, settings=settings
            )
            if text is not None:
                answer = text
            if payload is not None:
                result.handoff = payload
        else:
            answer = result.answer

        if result.handoff:
            await event_service.emit(
                db,
                bus,
                session_id=session_id,
                message_id=reply.id,
                event_type="handoff",
                payload=result.handoff,
            )

        await event_service.emit(
            db,
            bus,
            session_id=session_id,
            message_id=reply.id,
            event_type="route",
            payload={"route": result.route},
        )
        if result.citations:
            await event_service.emit(
                db,
                bus,
                session_id=session_id,
                message_id=reply.id,
                event_type="citation",
                payload={"citations": result.citations},
            )

        await _stream_answer(
            db,
            bus,
            session_id=session_id,
            message_id=reply.id,
            text=answer,
            batch_s=settings.sse_delta_batch_ms / 1000,
        )

        latency_ms = int((time.monotonic() - started) * 1000)
        await message_service.finish_reply(db, reply.id, content=answer, latency_ms=latency_ms)
        await event_service.emit(
            db,
            bus,
            session_id=session_id,
            message_id=reply.id,
            event_type="done",
            payload={
                "message_id": str(reply.id),
                "latency_ms": latency_ms,
                "route": result.route,
                "blocked": result.blocked,
                "guard_flags": result.guard_flags,
                "handoff": result.handoff,
            },
        )
    except AppError as exc:
        logger.warning("turn_failed", code=str(exc.code), session_id=str(session_id))
        await _fail(
            db,
            bus,
            session_id=session_id,
            message_id=reply.id,
            code=str(exc.code),
            message=exc.message,
            answer=answer,
        )
    except Exception as exc:
        logger.exception("turn_failed_unexpected", session_id=str(session_id))
        await _fail(
            db,
            bus,
            session_id=session_id,
            message_id=reply.id,
            code=str(ErrorCode.INTERNAL),
            message="服务内部错误",
            answer=answer,
        )
        logger.debug("turn_exception_detail", error=str(exc))
    finally:
        registry.release(session_id)


async def _fail(
    db: Db,
    bus: EventBus,
    *,
    session_id: UUID,
    message_id: UUID,
    code: str,
    message: str,
    answer: str,
) -> None:
    await message_service.finish_reply(
        db,
        message_id,
        content=answer,
        latency_ms=None,
        status="failed",
        error_code=code,
    )
    await event_service.emit(
        db,
        bus,
        session_id=session_id,
        message_id=message_id,
        event_type="error",
        payload={"code": code, "message": message},
    )


async def _stream_answer(
    db: Db,
    bus: EventBus,
    *,
    session_id: UUID,
    message_id: UUID,
    text: str,
    batch_s: float,
) -> None:
    """先审后发：全文已过 guard_out，这里只负责按节奏切块，让前端像流式。"""
    buffer: list[str] = []
    last_flush = time.monotonic()
    for start in range(0, len(text), CHUNK_SIZE):
        buffer.append(text[start : start + CHUNK_SIZE])
        now = time.monotonic()
        if now - last_flush >= batch_s:
            await _flush(db, bus, session_id, message_id, buffer)
            last_flush = now
        await asyncio.sleep(CHUNK_INTERVAL_S)
    await _flush(db, bus, session_id, message_id, buffer)


async def _flush(
    db: Db, bus: EventBus, session_id: UUID, message_id: UUID, buffer: list[str]
) -> None:
    if not buffer:
        return
    text = "".join(buffer)
    buffer.clear()
    await event_service.emit(
        db,
        bus,
        session_id=session_id,
        message_id=message_id,
        event_type="delta",
        payload={"text": text},
    )


async def _escalate(
    db: Db, *, session_id: UUID, user_text: str, settings: Settings
) -> tuple[dict[str, object] | None, str | None]:
    """投诉类直接转人工：入队成功就换掉回答；队列满就把原因原样告诉用户。"""
    try:
        row = await handoff_service.enqueue(
            db, session_id=session_id, reason=user_text, settings=settings
        )
    except AppError as exc:
        logger.warning("handoff_enqueue_failed", code=str(exc.code))
        return None, exc.message

    queue_size = await handoffs.count_queued(db)
    payload: dict[str, object] = {
        "handoff_id": str(row.id),
        "status": row.status,
        "priority": row.priority,
        "queue_size": queue_size,
    }
    return payload, prompts.load("handoff_started").format(position=queue_size)
