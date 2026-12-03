"""事件保留清理：按 GFC_EVENT_RETENTION_DAYS 分批删除过期 message_event。

为什么分批：单条 DELETE 扫全表会长时间锁行、撑大 WAL；
一次删 1 万条、删完立刻下一批，直到清空再睡。
"""

from __future__ import annotations

import asyncio

import structlog

from gfc_agent.config import Settings
from gfc_agent.storage.db import Db

logger = structlog.get_logger(__name__)


BATCH_SIZE = 10_000
IDLE_S = 3600.0

_PURGE_SQL = """
WITH doomed AS (
    SELECT id
    FROM message_event
    WHERE created_at < now() - make_interval(days => $1::int)
    ORDER BY id
    LIMIT $2
)
DELETE FROM message_event AS e
USING doomed
WHERE e.id = doomed.id
RETURNING e.id
"""


async def purge_once(db: Db, settings: Settings, *, batch_size: int = BATCH_SIZE) -> int:
    """删一批过期事件，返回本次删除行数（< batch_size 说明已清空）。"""
    rows = await db.fetch(_PURGE_SQL, settings.event_retention_days, batch_size)
    return len(rows)


async def run_forever(db: Db, settings: Settings) -> None:
    logger.info(
        "event_retention_started",
        retention_days=settings.event_retention_days,
        batch_size=BATCH_SIZE,
    )
    while True:
        try:
            deleted = await purge_once(db, settings)
        except asyncio.CancelledError:
            raise
        except Exception:
            # 清理失败不能影响业务：记日志，下一轮再试
            logger.warning("event_purge_failed", exc_info=True)
        else:
            if deleted:
                logger.info("events_purged", deleted=deleted)
                if deleted >= BATCH_SIZE:
                    continue  # 还有积压，不睡，继续下一批
        await asyncio.sleep(IDLE_S)
