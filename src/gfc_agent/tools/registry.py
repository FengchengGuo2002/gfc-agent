"""工具注册表：名称 → 规格 + 实现。

权限与核验门禁不在这里执行——工具只做数据访问，门禁在 agent/runtime.py，
那里能拿到会话、能调用 identity_service，也不会造成 tools → services 的反向依赖。
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from gfc_agent.tools.base import ToolContext, ToolResult, ToolSpec
from gfc_agent.tools.orders import ORDER_LOOKUP, run_order_lookup

Handler = Callable[[ToolContext, dict[str, object]], Awaitable[ToolResult]]

_SPECS: dict[str, ToolSpec] = {ORDER_LOOKUP.name: ORDER_LOOKUP}
_HANDLERS: dict[str, Handler] = {ORDER_LOOKUP.name: run_order_lookup}


def spec_for(name: str) -> ToolSpec | None:
    return _SPECS.get(name)


def all_specs() -> list[ToolSpec]:
    return list(_SPECS.values())


async def execute(name: str, *, ctx: ToolContext, args: dict[str, object]) -> ToolResult:
    handler = _HANDLERS.get(name)
    if handler is None:
        return ToolResult(ok=False, content=f"未知工具：{name}", error_code="TOOL_ERROR")
    return await handler(ctx, args)
