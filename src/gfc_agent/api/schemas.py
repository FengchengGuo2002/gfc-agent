"""HTTP 请求/响应模型：对外契约，内部行对象不直接暴露。"""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from gfc_agent.storage.models import HandoffRow


class CreateSessionIn(BaseModel):
    channel: str = Field(default="web", max_length=32)
    user_ref: str | None = Field(default=None, max_length=128)


class SessionOut(BaseModel):
    id: UUID
    status: str
    last_seq: int
    created_at: datetime
    closed_at: datetime | None
    verified_order_no: str | None = None
    verified_until: datetime | None = None


class PostMessageIn(BaseModel):
    # 上限对齐文档 §7.10：单条消息 ≤ 4000 字符
    content: str = Field(min_length=1, max_length=4000)
    client_msg_id: UUID | None = None


class PostMessageOut(BaseModel):
    message_id: UUID
    seq: int
    status: Literal["processing"] = "processing"
    stream_url: str


class MessageOut(BaseModel):
    id: UUID
    seq: int
    role: str
    content: str
    status: str
    created_at: datetime


class MessagePage(BaseModel):
    items: list[MessageOut]
    next_before_seq: int | None = None


class VerifyIn(BaseModel):
    order_no: str = Field(min_length=1, max_length=64)
    phone_tail: str = Field(min_length=4, max_length=4)


class OrderSummary(BaseModel):
    order_no: str
    status: str
    status_text: str
    amount_yuan: str
    carrier: str | None = None
    tracking_no: str | None = None
    address_masked: str | None = None


class VerifyOut(BaseModel):
    verified: bool = True
    order_no: str
    expires_at: datetime
    order: OrderSummary | None = None


class HandoffIn(BaseModel):
    reason: str = Field(default="", max_length=200)


class HandoffOut(BaseModel):
    id: UUID
    session_id: UUID
    reason: str
    priority: int
    status: str
    summary: str | None = None
    assignee: str | None = None
    created_at: datetime
    accepted_at: datetime | None = None
    resolved_at: datetime | None = None


class HandoffListOut(BaseModel):
    items: list[HandoffOut]


class AcceptIn(BaseModel):
    assignee: str = Field(min_length=1, max_length=64)


def to_handoff_out(row: HandoffRow) -> HandoffOut:
    """唯一的行对象 → 响应模型出口：会话路由与坐席路由共用，避免两处字段漂移。"""
    return HandoffOut(
        id=row.id,
        session_id=row.session_id,
        reason=row.reason,
        priority=row.priority,
        status=row.status,
        summary=row.summary,
        assignee=row.assignee,
        created_at=row.created_at,
        accepted_at=row.accepted_at,
        resolved_at=row.resolved_at,
    )


class SeatMessageIn(BaseModel):
    assignee: str = Field(min_length=1, max_length=64)
    content: str = Field(min_length=1, max_length=4000)


class SeatMessageOut(BaseModel):
    message_id: UUID
    seq: int
    content: str
    created_at: datetime


class ResolveIn(BaseModel):
    assignee: str = Field(min_length=1, max_length=64)
    summary: str | None = Field(default=None, max_length=500)
