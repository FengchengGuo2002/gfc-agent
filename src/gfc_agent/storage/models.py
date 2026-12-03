"""数据库行对象：仓储层返回的不可变快照，与表结构一一对应。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID


@dataclass(frozen=True, slots=True)
class SessionRow:
    id: UUID
    tenant_id: str
    channel: str
    user_ref: str | None
    status: str
    last_seq: int
    verified_order_no: str | None
    verified_until: datetime | None
    summary: str | None
    satisfaction: int | None
    meta: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    closed_at: datetime | None


@dataclass(frozen=True, slots=True)
class MessageRow:
    id: UUID
    session_id: UUID
    seq: int
    role: str
    content: str
    client_msg_id: UUID | None
    status: str
    intent: str | None
    citations: list[Any]
    usage: dict[str, Any]
    latency_ms: int | None
    error_code: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class MessageEventRow:
    id: int
    session_id: UUID
    message_id: UUID
    event_type: str
    payload: dict[str, Any]
    created_at: datetime


@dataclass(frozen=True, slots=True)
class HandoffRow:
    id: UUID
    session_id: UUID
    reason: str
    priority: int
    status: str
    assignee: str | None
    summary: str | None
    created_at: datetime
    accepted_at: datetime | None
    resolved_at: datetime | None


@dataclass(frozen=True, slots=True)
class TicketRow:
    id: UUID
    ticket_no: str
    session_id: UUID
    handoff_id: UUID
    title: str
    status: str
    created_at: datetime
    updated_at: datetime
