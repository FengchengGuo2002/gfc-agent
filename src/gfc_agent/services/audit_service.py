"""审计写入：业务失败不能因为审计失败而回滚，但也不能悄悄吞掉。"""

from __future__ import annotations

from typing import Any
from uuid import UUID

import structlog

from gfc_agent.storage.db import Db
from gfc_agent.storage.repos import audit

logger = structlog.get_logger(__name__)


async def record(
    db: Db | None,
    *,
    actor: str,
    action: str,
    session_id: UUID | None = None,
    detail: dict[str, Any] | None = None,
    ip: str | None = None,
) -> None:
    if db is None:
        logger.warning("audit_skipped_no_db", action=action, actor=actor)
        return
    try:
        await audit.record(
            db, actor=actor, action=action, session_id=session_id, detail=detail, ip=ip
        )
    except Exception as exc:  # 审计失败只告警，不改变业务结果
        logger.warning("audit_write_failed", action=action, error=type(exc).__name__)
