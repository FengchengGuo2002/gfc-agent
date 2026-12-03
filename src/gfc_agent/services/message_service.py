"""消息服务：落库用户消息、开占位回答、收尾。"""

from __future__ import annotations

from uuid import UUID, uuid4

from gfc_agent.errors import AppError, ErrorCode
from gfc_agent.services import session_service
from gfc_agent.storage.db import Db
from gfc_agent.storage.models import MessageRow
from gfc_agent.storage.repos import messages, sessions


async def receive_user_message(
    db: Db,
    *,
    session_id: UUID,
    content: str,
    client_msg_id: UUID | None,
) -> tuple[MessageRow, bool]:
    """返回 (消息行, 是否新建)。

    幂等命中必须返回 created=False：调用方据此跳过生成，
    否则一条用户消息会得到两个回答（历史 BUG-003）。
    """
    if client_msg_id is not None:
        existing = await messages.get_by_client_id(db, session_id, client_msg_id)
        if existing is not None:
            return existing, False

    session = await session_service.get(db, session_id)
    if session.status == "closed":
        raise AppError(ErrorCode.SESSION_CLOSED, "会话已关闭")

    seq = await sessions.alloc_seq(db, session_id)
    if seq is None:
        raise AppError(ErrorCode.SESSION_CLOSED, "会话已关闭")

    row, created = await messages.insert(
        db,
        message_id=uuid4(),
        session_id=session_id,
        seq=seq,
        role="user",
        content=content,
        client_msg_id=client_msg_id,
    )
    return row, created


async def start_reply(db: Db, *, session_id: UUID) -> MessageRow:
    """先占位一条 assistant 消息（status=processing），正文由 delta 事件补齐。"""
    seq = await sessions.alloc_seq(db, session_id)
    if seq is None:
        raise AppError(ErrorCode.SESSION_CLOSED, "会话已关闭")
    row, _ = await messages.insert(
        db,
        message_id=uuid4(),
        session_id=session_id,
        seq=seq,
        role="assistant",
        content="",
        status="processing",
    )
    return row


async def find_reply_for(db: Db, session_id: UUID, user_seq: int) -> MessageRow | None:
    """幂等命中时找回那条回答：约定回答紧跟在用户消息后一个 seq。"""
    return await messages.get_by_seq(db, session_id, user_seq + 1)


async def finish_reply(
    db: Db,
    message_id: UUID,
    *,
    content: str,
    latency_ms: int | None,
    status: str = "done",
    error_code: str | None = None,
) -> None:
    await messages.finish(
        db,
        message_id,
        content=content,
        status=status,
        latency_ms=latency_ms,
        error_code=error_code,
    )


async def find_by_client_id(db: Db, session_id: UUID, client_msg_id: UUID) -> MessageRow | None:
    """幂等查询：必须在抢并发锁之前调用，否则重复请求会被误判成 SESSION_BUSY。"""
    return await messages.get_by_client_id(db, session_id, client_msg_id)


async def history(
    db: Db,
    session_id: UUID,
    *,
    before_seq: int,
    user_text: str,
    limit: int = 16,
) -> list[dict[str, str]]:
    """取本轮之前的消息（时间正序），丢掉与当前输入重复的尾部用户消息。"""
    rows = await messages.list_recent(db, session_id, limit=limit + 1, before_seq=before_seq)
    ordered = list(reversed(rows))
    if ordered and ordered[-1].role == "user" and ordered[-1].content == user_text:
        ordered = ordered[:-1]
    return [{"role": row.role, "content": row.content} for row in ordered if row.content]
