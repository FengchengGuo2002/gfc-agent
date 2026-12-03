"""超时建单：先建单再改状态、重复扫描幂等、已接单不扫。"""

from __future__ import annotations

import re

import pytest

from gfc_agent.config import get_settings
from gfc_agent.services import handoff_service, handoff_worker
from gfc_agent.storage.db import Db
from gfc_agent.storage.models import SessionRow
from gfc_agent.storage.repos import handoffs, tickets

pytestmark = pytest.mark.integration

TICKET_NO = re.compile(r"^T\d{8}\d{4}$")


@pytest.fixture
def instant(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    settings = get_settings().model_copy(update={"handoff_timeout_s": 0})
    return settings


async def test_sweep_creates_ticket_and_times_out(db: Db, session: SessionRow, instant) -> None:  # type: ignore[no-untyped-def]
    row = await handoff_service.enqueue(
        db, session_id=session.id, reason="我要投诉", settings=instant
    )
    assert await handoff_worker.sweep_once(db, instant) >= 1

    ticket = await tickets.get_by_handoff(db, row.id)
    assert ticket is not None
    assert TICKET_NO.match(ticket.ticket_no)
    assert ticket.status == "open"

    refreshed = await handoffs.get(db, row.id)
    assert refreshed is not None
    assert refreshed.status == "timeout"


async def test_sweep_is_idempotent(db: Db, session: SessionRow, instant) -> None:  # type: ignore[no-untyped-def]
    await handoff_service.enqueue(db, session_id=session.id, reason="转人工", settings=instant)
    assert await handoff_worker.sweep_once(db, instant) >= 1
    # 第二轮：所有过期单都已经是 timeout，不会再产出工单
    assert await handoff_worker.sweep_once(db, instant) == 0


async def test_accepted_handoff_not_swept(db: Db, session: SessionRow, instant) -> None:  # type: ignore[no-untyped-def]
    row = await handoff_service.enqueue(
        db, session_id=session.id, reason="转人工", settings=instant
    )
    await handoff_service.accept(db, row.id, assignee="seat-1")
    await handoff_worker.sweep_once(db, instant)
    assert await tickets.get_by_handoff(db, row.id) is None
    refreshed = await handoffs.get(db, row.id)
    assert refreshed is not None
    assert refreshed.status == "accepted"
