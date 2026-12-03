"""audit_log 仓储：只写不查（P8 再做查询/导出）。"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from gfc_agent.storage.db import Db


async def record(
    db: Db,
    *,
    actor: str,
    action: str,
    session_id: UUID | None = None,
    detail: dict[str, Any] | None = None,
    ip: str | None = None,
) -> None:
    await db.execute(
        """
        INSERT INTO audit_log (session_id, actor, action, detail, ip)
        VALUES ($1, $2, $3, $4, $5)
        """,
        session_id,
        actor,
        action,
        detail or {},
        ip,
    )
