"""订单核验：订单号 + 手机号后四位。

安全要点（对齐文档 §7.6）：
- 不存明文：库里只有 HMAC-SHA256(secret, "订单号:尾号")；
- 不可枚举：订单不存在与尾号错误走同一条失败路径，且都先固定 sleep 50ms；
- 不可爆破：同会话 30 分钟内失败 3 次即锁（Redis 未接入，计数直接查 identity_verification）；
- 不越权：核验结果只写 session.verified_order_no / verified_until，换订单会覆盖。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

import structlog

from gfc_agent.config import Settings
from gfc_agent.errors import AppError, ErrorCode
from gfc_agent.observability import metrics
from gfc_agent.security.identity import hashes_equal, phone_hash
from gfc_agent.services.order_provider import OrderProvider
from gfc_agent.storage.db import Db
from gfc_agent.storage.models import SessionRow
from gfc_agent.storage.repos import sessions

logger = structlog.get_logger(__name__)

# 固定延迟：所有失败分支（参数错 / 订单不存在 / 尾号错）耗时一致，防订单号枚举
VERIFY_DELAY_S = 0.05


@dataclass(frozen=True, slots=True)
class VerifyOutcome:
    order_no: str
    expires_at: datetime


async def _recent_failures(db: Db, session_id: UUID, window_s: int) -> int:
    value = await db.fetchval(
        """
        SELECT count(*)
          FROM identity_verification
         WHERE session_id = $1
           AND result = 'fail'
           AND created_at > now() - make_interval(secs => $2::int)
        """,
        session_id,
        window_s,
    )
    return int(value or 0)


async def _record(
    db: Db,
    *,
    session_id: UUID,
    order_no: str,
    digest: str,
    ok: bool,
    ip: str | None,
) -> None:
    await db.execute(
        """
        INSERT INTO identity_verification (session_id, order_no, phone_hash, result, ip)
        VALUES ($1, $2, $3, $4, $5)
        """,
        session_id,
        order_no,
        digest,
        "ok" if ok else "fail",
        ip,
    )


async def verify(
    db: Db,
    *,
    session: SessionRow,
    order_no: str,
    phone_tail: str,
    provider: OrderProvider,
    settings: Settings,
    ip: str | None = None,
) -> VerifyOutcome:
    """核验订单；成功返回过期时间，失败抛 AppError。"""
    await asyncio.sleep(VERIFY_DELAY_S)

    if session.status == "closed":
        raise AppError(ErrorCode.SESSION_CLOSED, "会话已关闭，无法核验")

    failures = await _recent_failures(db, session.id, settings.verify_lock_s)
    if failures >= settings.verify_max_attempts:
        metrics.inc("verify_lock_total")
        raise AppError(ErrorCode.VERIFY_LOCKED, "核验失败次数过多，请稍后再试")

    digest = phone_hash(order_no, phone_tail, secret=settings.verify_hmac_secret)
    expected = await provider.get_phone_hash(order_no)
    ok = (
        len(phone_tail) == 4
        and phone_tail.isdigit()
        and expected is not None
        and hashes_equal(expected, digest)
    )

    if not ok:
        await _record(db, session_id=session.id, order_no=order_no, digest=digest, ok=False, ip=ip)
        remaining = max(settings.verify_max_attempts - failures - 1, 0)
        logger.info("verify_fail", session_id=str(session.id), remaining=remaining)
        raise AppError(
            ErrorCode.VERIFY_FAILED,
            "订单号或手机号后四位不正确",
            details={"remaining_attempts": remaining},
        )

    await _record(db, session_id=session.id, order_no=order_no, digest=digest, ok=True, ip=ip)
    updated = await sessions.set_verified(
        db, session.id, order_no=order_no, ttl_min=settings.verify_ttl_min
    )
    if updated is None or updated.verified_until is None:
        raise AppError(ErrorCode.SESSION_CLOSED, "会话已关闭，无法核验")
    logger.info("verify_ok", session_id=str(session.id), order_no=order_no)
    return VerifyOutcome(order_no=order_no, expires_at=updated.verified_until)


async def ensure_verified(db: Db, *, session: SessionRow, settings: Settings) -> str:
    """工具执行前的门禁：返回已核验订单号，否则抛 VERIFY_REQUIRED。

    每次使用顺延窗口（滑动 30 分钟）；上限 2 小时的硬顶暂未实现。
    """
    order_no = session.verified_order_no
    if not order_no or session.verified_until is None:
        raise AppError(ErrorCode.VERIFY_REQUIRED, "请先核验订单")
    if session.verified_until <= datetime.now(UTC):
        raise AppError(ErrorCode.VERIFY_REQUIRED, "核验已过期，请重新核验")
    await sessions.set_verified(db, session.id, order_no=order_no, ttl_min=settings.verify_ttl_min)
    return order_no
