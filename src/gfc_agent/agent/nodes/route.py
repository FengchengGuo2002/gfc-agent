"""意图分类：关键词快路优先，命中不了才问 cheap 模型。"""

from __future__ import annotations

import json

import structlog

from gfc_agent.agent import prompts
from gfc_agent.agent.deps import NodeDeps
from gfc_agent.agent.state import Route, TurnState
from gfc_agent.errors import AppError

logger = structlog.get_logger(__name__)

_COMPLAINT = ("投诉", "差评", "举报", "人工", "太差", "骗", "曝光")
_REFUND_INTENT = ("我要退款", "给我退款", "申请退款", "退钱", "假货")
_ORDER = ("订单", "物流", "运单", "快递单", "快递到哪", "我的快递", "收货地址", "改地址", "退换")
_PERSONAL = ("我的", "我这", "我这单", "这个订单", "这单", "帮我", "我要", "查一下", "查下", "查询")
_VALID: tuple[Route, ...] = ("consult", "order", "complaint", "other")


def _keyword_route(text: str) -> Route | None:
    if any(word in text for word in _COMPLAINT):
        return "complaint"
    if any(word in text for word in _REFUND_INTENT):
        return "complaint"
    # 订单意图必须「业务名词 + 指向本人」同时成立：
    # 「订单发货前能改地址吗」问的是规则，「我要改收货地址」才是操作。
    if any(word in text for word in _ORDER) and any(word in text for word in _PERSONAL):
        return "order"
    return None


async def route(state: TurnState, deps: NodeDeps) -> dict[str, object]:
    text = state.get("user_text", "")
    hit = _keyword_route(text)
    if hit is not None:
        return {"route": hit, "route_confidence": 1.0}

    try:
        result = await deps.complete(
            [
                {"role": "system", "content": prompts.load("route")},
                {"role": "user", "content": text},
            ],
            tier="cheap",
            temperature=0.0,
            response_format={"type": "json_object"},
            budget=deps.budget,
        )
        payload = json.loads(result.text)
        intent = str(payload.get("intent", "consult"))
        confidence = float(payload.get("confidence", 0.5))
    except (AppError, ValueError, KeyError, TypeError) as exc:
        logger.warning("route_model_failed", error=str(exc))
        return {"route": "consult", "route_confidence": 0.0}

    if intent not in _VALID:
        intent = "other"
    return {"route": intent, "route_confidence": confidence}
