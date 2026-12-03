"""LangGraph 装配：intake → guard_in → route → retrieve → compose → guard_out → respond。

节点只接收 state；依赖（settings / budget / complete）由 _bind 闭包注入。
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from langgraph.graph import END, START, StateGraph

from gfc_agent.agent.deps import NodeDeps
from gfc_agent.agent.nodes import (
    act,
    compose,
    guard_in,
    guard_out,
    intake,
    respond,
    retrieve,
    route,
)
from gfc_agent.agent.state import TurnState

# NodeFn = Callable[[TurnState, NodeDeps], Awaitable[dict[str, object]]]


# def _bind(fn: NodeFn, deps: NodeDeps) -> Callable[[TurnState], Awaitable[dict[str, object]]]:
#     async def _node(state: TurnState) -> dict[str, object]:
#         return await fn(state, deps)

#     return _node
NodeFn = Callable[[TurnState, NodeDeps], Awaitable[dict[str, object]]]


class _Bound:
    """把 (state, deps) 形态的节点绑成 langgraph 要的 (state) 形态。

    刻意用可调用对象而非闭包：mypy 把 Callable 类型匹配到泛型 Protocol
    `_Node[NodeInputT]` 时会把 NodeInputT 推成 Never，报
    "No overload variant of add_node matches"；可调用对象能正确求解。
    """

    __slots__ = ("_deps", "_fn")

    def __init__(self, fn: NodeFn, deps: NodeDeps) -> None:
        self._fn = fn
        self._deps = deps

    async def __call__(self, state: TurnState) -> dict[str, object]:
        return await self._fn(state, self._deps)


def _after_guard_in(state: TurnState) -> str:
    return "end" if state.get("blocked") else "route"


def build_graph(deps: NodeDeps) -> Any:
    """每次调用现编一张图：节点很少，微秒级开销，换来 deps 干净注入。"""
    graph: StateGraph[TurnState] = StateGraph(TurnState)
    graph.add_node("intake", _Bound(intake.intake, deps))
    graph.add_node("guard_in", _Bound(guard_in.guard_in, deps))
    graph.add_node("route", _Bound(route.route, deps))
    graph.add_node("act", _Bound(act.act, deps))
    graph.add_node("retrieve", _Bound(retrieve.retrieve, deps))
    graph.add_node("compose", _Bound(compose.compose, deps))
    graph.add_node("guard_out", _Bound(guard_out.guard_out, deps))
    graph.add_node("respond", _Bound(respond.respond, deps))

    graph.add_edge(START, "intake")
    graph.add_edge("intake", "guard_in")
    graph.add_conditional_edges("guard_in", _after_guard_in, {"end": END, "route": "route"})
    graph.add_edge("route", "act")
    graph.add_edge("act", "retrieve")
    graph.add_edge("retrieve", "compose")
    graph.add_edge("compose", "guard_out")
    graph.add_edge("guard_out", "respond")
    graph.add_edge("respond", END)
    return graph.compile()
