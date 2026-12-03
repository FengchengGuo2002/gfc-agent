"""FastAPI 应用工厂。"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import cast

import structlog
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from gfc_agent.agent.runtime import GraphRuntime, Runtime
from gfc_agent.api.routes import handoffs, health, sessions
from gfc_agent.config import get_settings
from gfc_agent.errors import AppError, ErrorCode
from gfc_agent.observability.logging import configure_logging
from gfc_agent.services import event_retention, handoff_worker
from gfc_agent.services.event_bus import EventBus
from gfc_agent.services.turn_service import TurnRegistry
from gfc_agent.storage.db import Database, Db, DbProbe

logger = structlog.get_logger(__name__)


def create_app(*, db: DbProbe | None = None, runtime: Runtime | None = None) -> FastAPI:
    """创建应用；测试可注入假 DB 以便不连真实数据库。"""
    settings = get_settings()
    configure_logging(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.bus = EventBus(queue_max=settings.stream_queue_max)
        app.state.turns = TurnRegistry()
        app.state.tasks = set()
        # app.state.runtime = runtime or GraphRuntime()
        app.state.runtime = runtime or GraphRuntime(db_getter=lambda: app.state.db)
        database: DbProbe = db if db is not None else Database(settings)
        try:
            await database.connect()
        except Exception:
            # DB 挂了也要能起服务：/healthz 保持 200，/readyz 返回 503
            logger.warning("database_unavailable", exc_info=True)
            app.state.db = None
        else:
            app.state.db = database
            logger.info("database_connected", env=settings.env)

        workers: list[asyncio.Task[None]] = []
        if app.state.db is not None and settings.env != "test":
            if settings.handoff_timeout_s > 0:
                workers.append(
                    asyncio.create_task(
                        handoff_worker.run_forever(cast(Db, app.state.db), settings)
                    )
                )
            if settings.event_retention_days > 0:
                workers.append(
                    asyncio.create_task(
                        event_retention.run_forever(cast(Db, app.state.db), settings)
                    )
                )

        yield

        # 先取消后台任务，再取消在跑的回答，最后关池：反过来会让任务拿着已关闭的池继续跑
        for worker in workers:
            worker.cancel()
        for worker in workers:
            with contextlib.suppress(asyncio.CancelledError):
                await worker
        pending: list[asyncio.Task[None]] = list(app.state.tasks)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        await database.close()

    app = FastAPI(title="GFC Agent", version="0.1.0", lifespan=lifespan)
    app.include_router(health.router)  # 待办
    app.include_router(sessions.router)
    app.include_router(handoffs.router)
    web_dir = Path(__file__).resolve().parents[3] / "web"
    if web_dir.is_dir():
        app.mount("/web", StaticFiles(directory=web_dir, html=True), name="web")

    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content=exc.to_payload())

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled_error")
        return JSONResponse(
            status_code=500,
            content=AppError(ErrorCode.INTERNAL, "服务内部错误").to_payload(),
        )

    return app
