"""工具执行：route=order 时查订单；其余路由不调工具。

工具调用应该由路由判断该不该走这条路，不能成为图上的必经之路。

事实进 state["tool"]，compose 只依据事实组织语言，模型不参与取数。
"""

from __future__ import annotations

from gfc_agent.agent.deps import NodeDeps
from gfc_agent.agent.state import ToolObservation, TurnState


async def act(state: TurnState, deps: NodeDeps) -> dict[str, object]:
    if state.get("route") != "order":
        return {}

    if deps.run_tool is None:
        return {
            "tool": ToolObservation(
                ok=False,
                name="order_lookup",
                content="订单服务暂不可用",
                error_code="TOOL_ERROR",
            )
        }

    result = await deps.run_tool("order_lookup", session_id=str(state.get("session_id") or ""))
    return {
        "tool": ToolObservation(
            ok=result.ok,
            name="order_lookup",
            content=result.content,
            error_code=result.error_code,
        )
    }
