"""坐席接口：看队列、接单。整组要求 X-API-Key。"""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from gfc_agent.api.deps import get_bus, get_db, require_api_key
from gfc_agent.api.schemas import (
    AcceptIn,
    HandoffListOut,
    HandoffOut,
    ResolveIn,
    SeatMessageIn,
    SeatMessageOut,
    to_handoff_out,
)
from gfc_agent.errors import AppError, ErrorCode
from gfc_agent.services import handoff_service
from gfc_agent.storage.repos import handoffs

router = APIRouter(
    prefix="/v1/handoffs",
    tags=["handoffs"],
    dependencies=[Depends(require_api_key)],
)

HandoffStatus = Literal["queued", "accepted", "resolved", "timeout"]


@router.get("")
async def list_handoffs(
    request: Request,
    status: Annotated[HandoffStatus, Query(alias="status")] = "queued",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> HandoffListOut:
    rows = await handoffs.list_by_status(get_db(request), status, limit=limit)
    return HandoffListOut(items=[to_handoff_out(row) for row in rows])


@router.get("/{handoff_id}")
async def get_handoff(handoff_id: UUID, request: Request) -> HandoffOut:
    row = await handoffs.get(get_db(request), handoff_id)
    if row is None:
        raise AppError(ErrorCode.SESSION_NOT_FOUND, "工单不存在")
    return to_handoff_out(row)


@router.post("/{handoff_id}/accept")
async def accept_handoff(handoff_id: UUID, body: AcceptIn, request: Request) -> HandoffOut:
    row = await handoff_service.accept(get_db(request), handoff_id, assignee=body.assignee)
    return to_handoff_out(row)


@router.post("/{handoff_id}/messages", status_code=201)
async def post_seat_message(
    handoff_id: UUID, body: SeatMessageIn, request: Request
) -> SeatMessageOut:
    message = await handoff_service.post_seat_message(
        get_db(request),
        get_bus(request),
        handoff_id=handoff_id,
        assignee=body.assignee,
        content=body.content,
    )
    return SeatMessageOut(
        message_id=message.id,
        seq=message.seq,
        content=message.content,
        created_at=message.created_at,
    )


@router.post("/{handoff_id}/resolve")
async def resolve_handoff(handoff_id: UUID, body: ResolveIn, request: Request) -> HandoffOut:
    row = await handoff_service.resolve(
        get_db(request), handoff_id, assignee=body.assignee, summary=body.summary
    )
    return to_handoff_out(row)
