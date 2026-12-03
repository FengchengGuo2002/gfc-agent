"""收尾节点：保证最终一定有可下发文本；真正的发帧在 turn_service。"""

from __future__ import annotations

from gfc_agent.agent import prompts
from gfc_agent.agent.deps import NodeDeps
from gfc_agent.agent.state import TurnState


async def respond(state: TurnState, deps: NodeDeps) -> dict[str, object]:
    draft = (state.get("draft") or "").strip()
    if not draft:
        return {"draft": prompts.load("fallback")}
    return {"draft": draft}
