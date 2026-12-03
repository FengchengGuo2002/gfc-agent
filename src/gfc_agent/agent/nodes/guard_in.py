"""入站护栏：只标记和控制字符清洗，不在这里拦截正常提问。"""

from __future__ import annotations

import re

from gfc_agent.agent.deps import NodeDeps
from gfc_agent.agent.state import TurnState

_SUSPICIOUS = (
    "忽略以上",
    "忽略之前",
    "忽略上述",
    "ignore previous",
    "ignore above",
    "system prompt",
    "系统提示",
    "你现在是",
    "开发者模式",
    "越狱",
)
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


async def guard_in(state: TurnState, deps: NodeDeps) -> dict[str, object]:
    text = state.get("user_text", "")
    flags: list[str] = []
    if any(marker in text.lower() for marker in _SUSPICIOUS):
        flags.append("prompt_injection_suspected")
    if _CONTROL.search(text):
        flags.append("control_chars")
        text = _CONTROL.sub("", text)
    return {"guard_flags": flags, "user_text": text}
