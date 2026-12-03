"""健康检查与指标端点。

liveness（/healthz）只证明进程活着，不碰数据库；
readiness（/readyz）才验证 DB 与 pgvector 可用。
"""

from __future__ import annotations

from fastapi import APIRouter, Request, Response
from fastapi.responses import PlainTextResponse

from gfc_agent.observability import metrics
from gfc_agent.storage.db import DbProbe

router = APIRouter(tags=["health"])


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/readyz")
async def readyz(request: Request, response: Response) -> dict[str, object]:
    database: DbProbe | None = request.app.state.db
    if database is None:
        response.status_code = 503
        return {"status": "degraded", "checks": {"db": False, "vector": None}}

    ready = await database.ping()
    vector = await database.vector_version() if ready else None
    if not ready or vector is None:
        response.status_code = 503
    return {"status": "ok" if ready else "degraded", "checks": {"db": ready, "vector": vector}}


@router.get("/metrics", response_class=PlainTextResponse, include_in_schema=False)
async def metrics_endpoint() -> PlainTextResponse:
    """Prometheus 抓取目标；单进程进程内计数，重启归零。"""
    return PlainTextResponse(
        metrics.render(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )
