"""运行时：跑图，把结果整理成 turn_service 能直接消费的形状。"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol
from uuid import UUID

import structlog

from gfc_agent.agent.deps import CompleteFn, NodeDeps
from gfc_agent.agent.graph import build_graph
from gfc_agent.agent.state import TurnState
from gfc_agent.config import get_settings
from gfc_agent.errors import AppError, ErrorCode
from gfc_agent.llm import client
from gfc_agent.llm.budget import Budget
from gfc_agent.rag import retriever
from gfc_agent.rag.embedding import Embedder, get_embedder
from gfc_agent.rag.retriever import RetrievalResult
from gfc_agent.services import identity_service
from gfc_agent.services.order_provider import build_order_provider
from gfc_agent.storage.db import Db
from gfc_agent.storage.repos import sessions
from gfc_agent.tools import registry
from gfc_agent.tools.base import ToolContext, ToolResult

logger = structlog.get_logger(__name__)


@dataclass(slots=True)
class TurnResult:
    answer: str
    route: str
    citations: list[dict[str, object]] = field(default_factory=list)
    guard_flags: list[str] = field(default_factory=list)
    blocked: bool = False
    latency_ms: int = 0
    handoff: dict[str, object] | None = None


class Runtime(Protocol):
    """turn_service 只依赖这个协议，测试可以注入假实现。"""

    async def run(
        self,
        *,
        session_id: str,
        user_text: str,
        history: list[dict[str, str]],
        budget: Budget,
    ) -> TurnResult: ...


class GraphRuntime:
    """默认实现：真跑 LangGraph；complete_fn / db_getter 可注入，测试不联网。"""

    def __init__(
        self,
        *,
        complete_fn: CompleteFn = client.complete,
        db_getter: Callable[[], Db | None] | None = None,
    ) -> None:
        self._complete = complete_fn
        self._db_getter = db_getter
        self._embedder: Embedder | None = None

    def _get_embedder(self) -> Embedder | None:
        if self._embedder is None:
            try:
                self._embedder = get_embedder(get_settings())
            except Exception:
                logger.warning("embedder_unavailable", exc_info=True)
                return None
        return self._embedder

    async def _retrieve(self, *, query: str) -> RetrievalResult | None:
        db = self._db_getter() if self._db_getter is not None else None
        if db is None:
            return None
        embedder = self._get_embedder()
        if embedder is None:
            return None
        return await retriever.retrieve(db, embedder, query=query, settings=get_settings())

    async def _run_tool(self, name: str, *, session_id: str) -> ToolResult:
        db = self._db_getter() if self._db_getter is not None else None
        if db is None:
            return ToolResult(ok=False, content="订单服务暂不可用", error_code="TOOL_ERROR")

        settings = get_settings()
        try:
            sid = UUID(session_id)
        except ValueError:
            return ToolResult(ok=False, content="会话标识非法", error_code="SESSION_NOT_FOUND")

        session_row = await sessions.get(db, sid)
        if session_row is None:
            return ToolResult(ok=False, content="会话不存在", error_code="SESSION_NOT_FOUND")

        spec = registry.spec_for(name)
        if spec is None:
            return ToolResult(ok=False, content=f"未知工具：{name}", error_code="TOOL_ERROR")

        order_no = ""
        if spec.requires_verification:
            try:
                order_no = await identity_service.ensure_verified(
                    db, session=session_row, settings=settings
                )
            except AppError as exc:
                return ToolResult(ok=False, content=exc.message, error_code=str(exc.code))

        ctx = ToolContext(
            db=db,
            session=session_row,
            provider=build_order_provider(db, settings.order_provider),
            settings=settings,
        )
        return await registry.execute(name, ctx=ctx, args={"order_no": order_no})

    async def run(
        self,
        *,
        session_id: str,
        user_text: str,
        history: list[dict[str, str]],
        budget: Budget,
    ) -> TurnResult:
        started = time.monotonic()
        deps = NodeDeps(
            settings=get_settings(),
            budget=budget,
            complete=self._complete,
            retrieve=self._retrieve,
            run_tool=self._run_tool,
        )
        graph = build_graph(deps)
        state: TurnState = {
            "session_id": session_id,
            "user_text": user_text,
            "history": history,
            "guard_flags": [],
        }

        final: TurnState = await graph.ainvoke(state)

        error = final.get("error")
        if error:
            if error == "MESSAGE_TOO_LONG":
                raise AppError(ErrorCode.MESSAGE_TOO_LONG, "单条消息不能超过 4000 字")
            raise AppError(ErrorCode.INTERNAL, "消息内容为空")

        raw_citations = final.get("citations") or []
        return TurnResult(
            answer=str(final.get("draft") or ""),
            route=str(final.get("route") or "consult"),
            citations=[dict(item) for item in raw_citations],
            guard_flags=list(final.get("guard_flags") or []),
            blocked=bool(final.get("blocked")),
            latency_ms=int((time.monotonic() - started) * 1000),
        )
