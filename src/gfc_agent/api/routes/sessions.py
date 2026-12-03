"""会话与消息路由：POST 立即 202 + stream_url，流式只走 /stream。"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID, uuid4

import structlog
from fastapi import APIRouter, Query, Request, status
from sse_starlette import EventSourceResponse, ServerSentEvent

from gfc_agent.api.deps import get_bus, get_db, get_turns
from gfc_agent.api.schemas import (
    CreateSessionIn,
    HandoffIn,
    HandoffOut,
    MessageOut,
    MessagePage,
    OrderSummary,
    PostMessageIn,
    PostMessageOut,
    SessionOut,
    VerifyIn,
    VerifyOut,
    to_handoff_out,
)
from gfc_agent.config import get_settings
from gfc_agent.errors import AppError, ErrorCode
from gfc_agent.observability import metrics
from gfc_agent.services import (
    event_service,
    handoff_service,
    identity_service,
    message_service,
    session_service,
    turn_service,
)
from gfc_agent.services.event_bus import EventBus
from gfc_agent.services.event_service import REPLAY_BATCH, replay
from gfc_agent.services.order_provider import build_order_provider, status_text
from gfc_agent.storage.db import Db
from gfc_agent.storage.models import MessageEventRow, MessageRow, SessionRow
from gfc_agent.storage.repos import messages as message_repo
from gfc_agent.storage.repos import sessions as session_repo

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/v1/sessions", tags=["sessions"])


def _session_out(row: SessionRow) -> SessionOut:
    return SessionOut(
        id=row.id,
        status=row.status,
        last_seq=row.last_seq,
        created_at=row.created_at,
        closed_at=row.closed_at,
        verified_order_no=row.verified_order_no,
        verified_until=row.verified_until,
    )


def _message_out(row: MessageRow) -> MessageOut:
    return MessageOut(
        id=row.id,
        seq=row.seq,
        role=row.role,
        content=row.content,
        status=row.status,
        created_at=row.created_at,
    )


def _to_sse(row: MessageEventRow) -> ServerSentEvent:
    return ServerSentEvent(
        id=str(row.id),
        event=row.event_type,
        data=json.dumps(row.payload, ensure_ascii=False),
    )


# @router.post("", status_code=status.HTTP_201_CREATED)
# async def create_session(body: CreateSessionIn, request: Request) -> SessionOut:
#     row = await session_service.create(
#         get_db(request), channel=body.channel, user_ref=body.user_ref
#     )
#     return _session_out(row)

GREETING = "你好，我是客服助手，请描述你的问题。"


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_session(body: CreateSessionIn, request: Request) -> SessionOut:
    db = get_db(request)
    row = await session_service.create(db, channel=body.channel, user_ref=body.user_ref)

    seq = await session_repo.alloc_seq(db, row.id)
    if seq is not None:
        await message_repo.insert(
            db,
            message_id=uuid4(),
            session_id=row.id,
            seq=seq,
            role="assistant",
            content=GREETING,
            status="done",
        )

    return _session_out(await session_service.get(db, row.id))


@router.get("/{session_id}")
async def get_session(session_id: UUID, request: Request) -> SessionOut:
    return _session_out(await session_service.get(get_db(request), session_id))


@router.post("/{session_id}/close")
async def close_session(session_id: UUID, request: Request) -> SessionOut:
    return _session_out(await session_service.close(get_db(request), session_id))


@router.post("/{session_id}/verify")
async def verify_identity(session_id: UUID, body: VerifyIn, request: Request) -> VerifyOut:
    db = get_db(request)
    settings = get_settings()
    session = await session_service.get(db, session_id)
    provider = build_order_provider(db, settings.order_provider)
    outcome = await identity_service.verify(
        db,
        session=session,
        order_no=body.order_no,
        phone_tail=body.phone_tail,
        provider=provider,
        settings=settings,
        ip=request.client.host if request.client else None,
    )
    order = await provider.get_order(outcome.order_no)
    summary = (
        OrderSummary(
            order_no=order.order_no,
            status=order.status,
            status_text=status_text(order.status),
            amount_yuan=order.amount_yuan,
            carrier=order.carrier,
            tracking_no=order.tracking_no,
            address_masked=order.address_masked,
        )
        if order is not None
        else None
    )
    return VerifyOut(order_no=outcome.order_no, expires_at=outcome.expires_at, order=summary)


@router.post("/{session_id}/handoff", status_code=status.HTTP_201_CREATED)
async def create_handoff(session_id: UUID, body: HandoffIn, request: Request) -> HandoffOut:
    db = get_db(request)
    await session_service.get(db, session_id)
    row = await handoff_service.enqueue(
        db,
        session_id=session_id,
        reason=body.reason,
        settings=get_settings(),
        ip=request.client.host if request.client else None,
    )
    return to_handoff_out(row)


@router.post("/{session_id}/messages", status_code=status.HTTP_202_ACCEPTED)
async def post_message(session_id: UUID, body: PostMessageIn, request: Request) -> PostMessageOut:
    db = get_db(request)
    bus = get_bus(request)
    turns = get_turns(request)

    # 会话不存在要在抢锁之前就返回 404，否则会白白占一次锁
    await session_service.get(db, session_id)

    # 幂等必须在抢锁之前判断：重复请求应当拿回原回答，而不是 409
    if body.client_msg_id is not None:
        existing = await message_service.find_by_client_id(db, session_id, body.client_msg_id)
        if existing is not None:
            reply = await message_service.find_reply_for(db, session_id, existing.seq)
            if reply is None:
                # 用户消息已落库、回答还没建好：极小的时间窗，让客户端重试
                raise AppError(ErrorCode.SESSION_BUSY, "上一轮还在准备中，请稍后重试")
            return PostMessageOut(
                message_id=reply.id, seq=reply.seq, stream_url=_stream_url(session_id)
            )

    if not turns.try_acquire(session_id):
        raise AppError(ErrorCode.SESSION_BUSY, "该会话上一轮回答还没结束")

    try:
        user_row, created = await message_service.receive_user_message(
            db, session_id=session_id, content=body.content, client_msg_id=body.client_msg_id
        )
        if not created:
            # 跨进程/重启后的兜底：库里已有这条用户消息，决不能再生成第二个回答
            reply = await message_service.find_reply_for(db, session_id, user_row.seq)
            if reply is None:
                raise AppError(ErrorCode.SESSION_BUSY, "上一轮还在准备中，请稍后重试")
            turns.release(session_id)
            return PostMessageOut(
                message_id=reply.id, seq=reply.seq, stream_url=_stream_url(session_id)
            )

        reply = await message_service.start_reply(db, session_id=session_id)
        await event_service.emit(
            db,
            bus,
            session_id=session_id,
            message_id=reply.id,
            event_type="ack",
            payload={"message_id": str(reply.id), "seq": reply.seq},
        )

        task = asyncio.create_task(
            turn_service.run_turn(
                db,
                bus,
                runtime=request.app.state.runtime,
                registry=turns,
                session_id=session_id,
                reply=reply,
                user_text=user_row.content,
            )
        )
        tasks: set[asyncio.Task[None]] = request.app.state.tasks
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        task.add_done_callback(_log_task_result)

        return PostMessageOut(
            message_id=reply.id, seq=reply.seq, stream_url=_stream_url(session_id)
        )
    except BaseException:
        turns.release(session_id)
        raise


def _stream_url(session_id: UUID) -> str:
    return f"/v1/sessions/{session_id}/stream"


def _log_task_result(task: asyncio.Task[None]) -> None:
    """必须取一次 exception()，否则异常被静默吞掉（BUG-002）。"""
    if task.cancelled():
        return
    exc = task.exception()
    if exc is not None:
        logger.error("turn_task_failed", exc_info=exc)


@router.get("/{session_id}/messages")
async def list_messages(
    session_id: UUID,
    request: Request,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    before_seq: Annotated[int | None, Query(ge=1)] = None,
) -> MessagePage:
    db = get_db(request)
    await session_service.get(db, session_id)
    rows = await message_repo.list_recent(db, session_id, limit=limit + 1, before_seq=before_seq)
    page = rows[:limit]
    return MessagePage(
        items=[_message_out(row) for row in page],
        next_before_seq=page[-1].seq - 1 if len(rows) > limit and page else None,
    )


@router.get("/{session_id}/stream")
async def stream_events(
    session_id: UUID,
    request: Request,
    last_event_id: Annotated[int | None, Query(ge=0)] = None,
) -> EventSourceResponse:
    db = get_db(request)
    await session_service.get(db, session_id)

    cursor = last_event_id
    if cursor is None:
        raw = request.headers.get("Last-Event-ID")
        cursor = int(raw) if raw and raw.isdigit() else 0

    settings = get_settings()
    if cursor > 0:
        metrics.inc("sse_reconnect_total")
    return EventSourceResponse(
        _events(request, db, get_bus(request), session_id, cursor),
        ping=settings.sse_ping_s,
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
    )


async def _events(
    request: Request, db: Db, bus: EventBus, session_id: UUID, start: int
) -> AsyncIterator[ServerSentEvent]:
    """先订阅再回放：订阅在前保证「回放期间新产生的事件」不会丢。"""
    cursor = start
    async with bus.subscribe(session_id) as queue:
        while True:
            rows = await replay(db, session_id, after_id=cursor)
            if not rows:
                break
            for row in rows:
                if row.id <= cursor:
                    continue
                cursor = row.id
                yield _to_sse(row)
            if len(rows) < REPLAY_BATCH:
                break

        while True:
            if await request.is_disconnected():
                return
            try:
                item = await asyncio.wait_for(queue.get(), timeout=1.0)
            except TimeoutError:
                continue
            if item is None:
                yield ServerSentEvent(
                    event="error",
                    data=json.dumps(
                        {
                            "error": {
                                "code": str(ErrorCode.STREAM_SLOW),
                                "message": "客户端消费过慢，连接已断开",
                                "retryable": True,
                            }
                        },
                        ensure_ascii=False,
                    ),
                )
                return
            if item.id <= cursor:
                continue
            cursor = item.id
            yield _to_sse(item)
