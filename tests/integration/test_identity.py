"""核验服务集成测试：真实库、真实 HMAC，不联外网。"""

from __future__ import annotations

from datetime import UTC, datetime

import asyncpg
import pytest

from gfc_agent.config import get_settings
from gfc_agent.errors import AppError, ErrorCode
from gfc_agent.services import identity_service
from gfc_agent.services.order_provider import build_order_provider
from gfc_agent.storage.db import Db
from gfc_agent.storage.models import SessionRow
from gfc_agent.storage.repos import sessions

pytestmark = pytest.mark.integration

ORDER_NO = "SO20261201001"
PHONE_TAIL = "8866"


@pytest.fixture(autouse=True)
async def _seeded_orders(seeded_orders: None) -> None:
    """本模块所有用例都依赖演示订单，自行准备，不依赖外部脚本。"""


async def _verify(
    db: Db,
    session: SessionRow,
    *,
    order_no: str = ORDER_NO,
    phone_tail: str = PHONE_TAIL,
) -> identity_service.VerifyOutcome:
    settings = get_settings()
    return await identity_service.verify(
        db,
        session=session,
        order_no=order_no,
        phone_tail=phone_tail,
        provider=build_order_provider(db, settings.order_provider),
        settings=settings,
    )


async def test_verify_ok_marks_session(db: Db, pool: asyncpg.Pool, session: SessionRow) -> None:
    outcome = await _verify(db, session)
    assert outcome.order_no == ORDER_NO
    assert outcome.expires_at > datetime.now(UTC)

    refreshed = await sessions.get(pool, session.id)
    assert refreshed is not None
    assert refreshed.verified_order_no == ORDER_NO
    assert refreshed.verified_until is not None
    assert refreshed.verified_until > datetime.now(UTC)


async def test_wrong_tail_rejected(db: Db, session: SessionRow) -> None:
    with pytest.raises(AppError) as exc:
        await _verify(db, session, phone_tail="0000")
    assert exc.value.code is ErrorCode.VERIFY_FAILED
    assert exc.value.details["remaining_attempts"] == 2


async def test_unknown_order_rejected(db: Db, session: SessionRow) -> None:
    with pytest.raises(AppError) as exc:
        await _verify(db, session, order_no="SO_NOT_EXIST")
    assert exc.value.code is ErrorCode.VERIFY_FAILED


async def test_non_digit_tail_rejected(db: Db, session: SessionRow) -> None:
    with pytest.raises(AppError) as exc:
        await _verify(db, session, phone_tail="abcd")
    assert exc.value.code is ErrorCode.VERIFY_FAILED


async def test_lock_after_max_attempts(db: Db, session: SessionRow) -> None:
    for _ in range(get_settings().verify_max_attempts):
        with pytest.raises(AppError) as exc:
            await _verify(db, session, phone_tail="0000")
        assert exc.value.code is ErrorCode.VERIFY_FAILED

    with pytest.raises(AppError) as exc:
        await _verify(db, session, phone_tail="0000")
    assert exc.value.code is ErrorCode.VERIFY_LOCKED


async def test_locked_session_cannot_verify_correctly_either(db: Db, session: SessionRow) -> None:
    for _ in range(get_settings().verify_max_attempts):
        with pytest.raises(AppError):
            await _verify(db, session, phone_tail="0000")

    # 锁定后即使给对尾号也要拒：否则锁定可被正确输入绕过
    with pytest.raises(AppError) as exc:
        await _verify(db, session)
    assert exc.value.code is ErrorCode.VERIFY_LOCKED


async def test_ensure_verified_gate(db: Db, pool: asyncpg.Pool, session: SessionRow) -> None:
    settings = get_settings()

    with pytest.raises(AppError) as exc:
        await identity_service.ensure_verified(db, session=session, settings=settings)
    assert exc.value.code is ErrorCode.VERIFY_REQUIRED

    await _verify(db, session)
    refreshed = await sessions.get(pool, session.id)
    assert refreshed is not None
    assert (
        await identity_service.ensure_verified(db, session=refreshed, settings=settings) == ORDER_NO
    )

    await sessions.clear_verified(db, session.id)
    cleared = await sessions.get(pool, session.id)
    assert cleared is not None
    with pytest.raises(AppError) as exc:
        await identity_service.ensure_verified(db, session=cleared, settings=settings)
    assert exc.value.code is ErrorCode.VERIFY_REQUIRED


async def test_closed_session_rejected(pool: asyncpg.Pool, db: Db) -> None:
    row = await sessions.create(pool, channel="web")
    try:
        await sessions.close(pool, row.id)
        closed = await sessions.get(pool, row.id)
        assert closed is not None
        with pytest.raises(AppError) as exc:
            await _verify(db, closed)
        assert exc.value.code is ErrorCode.SESSION_CLOSED
    finally:
        await pool.execute("DELETE FROM session WHERE id = $1", row.id)
