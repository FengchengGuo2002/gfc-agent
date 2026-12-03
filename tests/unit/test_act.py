"""act / compose 的订单分支：不打数据库、不调真模型。"""

from __future__ import annotations

from gfc_agent.agent import prompts
from gfc_agent.agent.deps import CompleteFn, NodeDeps, RunToolFn
from gfc_agent.agent.nodes import act, compose
from gfc_agent.agent.state import TurnState
from gfc_agent.config import get_settings
from gfc_agent.llm.budget import Budget
from gfc_agent.llm.client import LLMResult
from gfc_agent.tools.base import ToolResult


def _deps(*, run_tool: RunToolFn | None = None, complete: CompleteFn | None = None) -> NodeDeps:
    async def _refuse(*_: object, **__: object) -> LLMResult:
        raise AssertionError("本用例不应调用模型")

    return NodeDeps(
        settings=get_settings(),
        budget=Budget(limit=1000),
        complete=_refuse if complete is None else complete,
        run_tool=run_tool,
    )


async def test_act_skips_non_order_route() -> None:
    called = False

    async def _run(*_: object, **__: object) -> ToolResult:
        nonlocal called
        called = True
        return ToolResult(ok=True, content="不该被调用")

    out = await act.act({"route": "consult", "session_id": "s"}, _deps(run_tool=_run))
    assert out == {}
    assert called is False


async def test_act_without_runner_reports_tool_error() -> None:
    out = await act.act({"route": "order", "session_id": "s"}, _deps())
    tool = out["tool"]
    assert isinstance(tool, dict)
    assert tool["ok"] is False
    assert tool["error_code"] == "TOOL_ERROR"


async def test_act_order_route_collects_facts() -> None:
    async def _run(*_: object, **__: object) -> ToolResult:
        return ToolResult(ok=True, content="状态：已发货")

    out = await act.act({"route": "order", "session_id": "s"}, _deps(run_tool=_run))
    tool = out["tool"]
    assert isinstance(tool, dict)
    assert tool["ok"] is True
    assert "已发货" in str(tool["content"])


async def test_compose_order_requires_verification() -> None:
    state: TurnState = {
        "route": "order",
        "user_text": "我的订单到哪了",
        "tool": {
            "ok": False,
            "name": "order_lookup",
            "content": "请先核验",
            "error_code": "VERIFY_REQUIRED",
        },
    }
    out = await compose.compose(state, _deps())
    assert out["draft"] == prompts.load("verify_required")


async def test_compose_order_locked() -> None:
    state: TurnState = {
        "route": "order",
        "user_text": "我的订单到哪了",
        "tool": {
            "ok": False,
            "name": "order_lookup",
            "content": "已锁定",
            "error_code": "VERIFY_LOCKED",
        },
    }
    out = await compose.compose(state, _deps())
    assert out["draft"] == prompts.load("verify_locked")


async def test_compose_order_uses_model_with_facts() -> None:
    seen: list[object] = []

    async def _complete(messages: object, **_: object) -> LLMResult:
        seen.append(messages)
        return LLMResult(text="您的订单已发货，运单号 SF1234567890。", model="fake")

    state: TurnState = {
        "route": "order",
        "user_text": "我的订单到哪了",
        "tool": {
            "ok": True,
            "name": "order_lookup",
            "content": "状态：已发货\n承运商：顺丰",
            "error_code": None,
        },
    }
    out = await compose.compose(state, _deps(complete=_complete))
    assert out["draft"] == "您的订单已发货，运单号 SF1234567890。"
    assert len(seen) == 1
