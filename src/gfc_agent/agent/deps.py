"""节点依赖：模型与检索都以函数注入，测试时不联网。"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from gfc_agent.config import Settings
from gfc_agent.llm.budget import Budget
from gfc_agent.llm.client import LLMResult
from gfc_agent.rag.retriever import RetrievalResult
from gfc_agent.tools.base import ToolResult

CompleteFn = Callable[..., Awaitable[LLMResult]]
RetrieveFn = Callable[..., Awaitable[RetrievalResult | None]]
RunToolFn = Callable[..., Awaitable[ToolResult]]


@dataclass(slots=True)
class NodeDeps:
    settings: Settings
    budget: Budget
    complete: CompleteFn
    retrieve: RetrieveFn | None = None
    run_tool: RunToolFn | None = None

    def __post_init__(self) -> None:
        # 不允许把 budget 和 complete 拆开传：一旦漏传，记账就失真
        if self.budget.limit <= 0:
            raise ValueError("budget.limit 必须为正数")
