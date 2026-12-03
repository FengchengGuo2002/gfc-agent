"""生成回答：拼 prompt、调主模型、拿到完整文本（非流式，先审后发）。"""

from __future__ import annotations

import structlog

from gfc_agent.agent import prompts
from gfc_agent.agent.deps import NodeDeps
from gfc_agent.agent.state import Citation, TurnState

logger = structlog.get_logger(__name__)

# 历史裁剪：条数与字符数双上限，保证单轮不超 12k token 预算
MAX_HISTORY_MESSAGES = 16
MAX_HISTORY_CHARS = 6000

# P3/P4 只有咨询类能真回答；订单与投诉要等 P5/P6
_NOT_READY_ROUTES = ("order", "complaint")

# 有引用时才追加的硬约束：不给模型自由发挥的空间
_RAG_RULES = (
    "回答只能依据【参考资料】的内容，不要补充资料之外的事实。\n"
    "每个事实性结论都要在句末用 [k1] 这样的标记注明出处，多个来源写 [k1][k2]。\n"
    "资料里没有的信息，直接说暂时查不到，并建议用户转人工，不要猜测。"
)


def _system_prompt(citations: list[Citation]) -> str:
    base = prompts.load("system") + "\n\n" + prompts.load("compose_consult")
    if citations:
        return base + "\n\n" + _RAG_RULES
    return base


def _citations_block(citations: list[Citation]) -> str:
    lines = ["【参考资料】"]
    for item in citations:
        lines.append(f"[{item['kid']}] {item['title']} > {item['heading']}")
        lines.append(item["text"])
        lines.append("")
    return "\n".join(lines).strip()


def build_messages(state: TurnState) -> list[dict[str, str]]:
    """system（+ 资料块）+ 裁剪后的历史 + 本轮用户输入。"""
    citations = list(state.get("citations") or [])
    messages: list[dict[str, str]] = [{"role": "system", "content": _system_prompt(citations)}]
    if citations:
        messages.append({"role": "system", "content": _citations_block(citations)})

    history = state.get("history") or []
    kept: list[dict[str, str]] = []
    chars = 0
    for item in reversed(history):
        content = str(item.get("content", ""))
        if len(kept) >= MAX_HISTORY_MESSAGES or chars + len(content) > MAX_HISTORY_CHARS:
            break
        kept.append({"role": str(item.get("role", "user")), "content": content})
        chars += len(content)
    messages.extend(reversed(kept))
    messages.append({"role": "user", "content": state.get("user_text", "")})
    return messages


async def _compose_order(state: TurnState, deps: NodeDeps) -> dict[str, object]:
    tool = state.get("tool")
    if tool is None or not tool["ok"]:
        code = "" if tool is None else str(tool["error_code"] or "")
        if code == "VERIFY_REQUIRED":
            return {"draft": prompts.load("verify_required"), "prompt_messages": []}
        if code == "VERIFY_LOCKED":
            return {"draft": prompts.load("verify_locked"), "prompt_messages": []}
        return {"draft": prompts.load("order_unavailable"), "prompt_messages": []}

    facts = "\n".join(
        [
            prompts.load("system"),
            "",
            prompts.load("compose_order"),
        ]
    )
    messages: list[dict[str, str]] = [
        {"role": "system", "content": facts},
        {
            "role": "user",
            "content": f"{state.get('user_text', '')}\n\n【订单事实】\n{tool['content']}",
        },
    ]
    result = await deps.complete(
        messages,
        tier="main",
        temperature=0.2,
        budget=deps.budget,
    )
    return {"prompt_messages": messages, "draft": result.text.strip()}


async def compose(state: TurnState, deps: NodeDeps) -> dict[str, object]:
    route_name = state.get("route", "consult")
    if route_name == "order":
        return await _compose_order(state, deps)
    if route_name in _NOT_READY_ROUTES:
        logger.info("compose_route_not_ready", route=route_name)
        return {"draft": prompts.load("fallback"), "prompt_messages": []}

    messages = build_messages(state)
    result = await deps.complete(
        messages,
        tier="main",
        temperature=0.3,
        budget=deps.budget,
    )
    return {"prompt_messages": messages, "draft": result.text.strip()}
