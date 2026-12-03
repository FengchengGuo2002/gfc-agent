"""图与运行时：用假模型跑通七节点，不联网。"""

from __future__ import annotations

import pytest

from gfc_agent.agent.runtime import GraphRuntime
from gfc_agent.errors import AppError
from gfc_agent.llm.budget import Budget
from gfc_agent.llm.client import LLMResult


async def fake_complete(*_: object, **__: object) -> LLMResult:
    return LLMResult(text="可以在订单页申请退货。", model="fake")


async def test_consult_route_uses_model() -> None:
    runtime = GraphRuntime(complete_fn=fake_complete)
    result = await runtime.run(
        session_id="s1", user_text="这个杯子怎么保养", history=[], budget=Budget(limit=1000)
    )
    assert result.route == "consult"
    assert result.answer == "可以在订单页申请退货。"


async def test_order_route_short_circuits_model() -> None:
    async def boom(*_: object, **__: object) -> LLMResult:
        raise AssertionError("order 路由不该调模型")

    runtime = GraphRuntime(complete_fn=boom)
    result = await runtime.run(
        session_id="s1", user_text="我的订单到哪了", history=[], budget=Budget(limit=1000)
    )
    assert result.route == "order"
    assert result.answer


async def test_too_long_message_raises() -> None:
    runtime = GraphRuntime(complete_fn=fake_complete)
    with pytest.raises(AppError):
        await runtime.run(
            session_id="s1", user_text="x" * 4001, history=[], budget=Budget(limit=1000)
        )


async def test_redline_answer_is_replaced() -> None:
    async def bad(*_: object, **__: object) -> LLMResult:
        return LLMResult(text="我们保证百分百赔付。", model="fake")

    runtime = GraphRuntime(complete_fn=bad)
    result = await runtime.run(
        session_id="s1", user_text="怎么保养杯子", history=[], budget=Budget(limit=1000)
    )
    assert "百分百" not in result.answer
    assert result.blocked is True
