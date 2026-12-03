"""入站归一：去空白、查空串与长度，不做语义判断。"""

from __future__ import annotations

from gfc_agent.agent.deps import NodeDeps
from gfc_agent.agent.state import TurnState

MAX_CHARS = 4000


async def intake(state: TurnState, deps: NodeDeps) -> dict[str, object]:
    text = state.get("user_text", "").strip()
    if not text:
        return {"blocked": True, "error": "EMPTY_MESSAGE"}
    if len(text) > MAX_CHARS:
        return {"blocked": True, "error": "MESSAGE_TOO_LONG"}
    return {"user_text": text, "blocked": False, "error": None}
