"""投诉类自动转人工：入队、事件、回复文案三件事一起验。"""

from __future__ import annotations

from uuid import uuid4

import pytest

from gfc_agent.agent.runtime import TurnResult
from gfc_agent.llm.budget import Budget
from gfc_agent.services import turn_service
from gfc_agent.services.event_bus import EventBus
from gfc_agent.storage.db import Db
from gfc_agent.storage.models import SessionRow
from gfc_agent.storage.repos import handoffs
from gfc_agent.storage.repos import messages as message_repo
from gfc_agent.storage.repos import sessions as session_repo

pytestmark = pytest.mark.integration


class _ComplaintRuntime:
    async def run(
        self,
        *,
        session_id: str,
        user_text: str,
        history: list[dict[str, str]],
        budget: Budget,
    ) -> TurnResult:
        return TurnResult(answer="（将被转人工替换）", route="complaint")


async def test_complaint_message_enqueues_handoff(db: Db, session: SessionRow) -> None:
    seq = await session_repo.alloc_seq(db, session.id)
    assert seq is not None
    await message_repo.insert(
        db,
        message_id=uuid4(),
        session_id=session.id,
        seq=seq,
        role="user",
        content="我要投诉，等了三天还没发货",
    )
    reply, _ = await message_repo.insert(
        db,
        message_id=uuid4(),
        session_id=session.id,
        seq=seq + 1,
        role="assistant",
        content="",
        status="processing",
    )

    bus = EventBus(queue_max=100)
    registry = turn_service.TurnRegistry()
    seen: list[str] = []

    async with bus.subscribe(session.id) as queue:
        await turn_service.run_turn(
            db,
            bus,
            runtime=_ComplaintRuntime(),
            registry=registry,
            session_id=session.id,
            reply=reply,
            user_text="我要投诉，等了三天还没发货",
        )
        while not queue.empty():
            item = queue.get_nowait()
            if item is not None:
                seen.append(item.event_type)

    assert "handoff" in seen
    assert "done" in seen

    queued = [r for r in await handoffs.list_by_status(db, "queued") if r.session_id == session.id]
    assert len(queued) == 1
    assert queued[0].priority == 1

    stored = await message_repo.get(db, reply.id)
    assert stored is not None
    assert stored.status == "done"
    assert "转接人工" in stored.content
