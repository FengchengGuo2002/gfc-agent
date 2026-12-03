"""图状态：节点之间只通过这个 TypedDict 传数据。

约定：
- total=False：节点只写自己负责的字段，其余保持缺省；
- 节点不碰数据库、不发事件，副作用统一由 turn_service 负责。
"""

from __future__ import annotations

from typing import Literal, TypedDict

Route = Literal["consult", "order", "complaint", "other"]


class Citation(TypedDict):
    kid: str
    chunk_id: str
    title: str
    heading: str
    text: str
    score: float


class ToolObservation(TypedDict):
    ok: bool
    name: str
    content: str
    error_code: str | None


class TurnState(TypedDict, total=False):
    session_id: str
    user_text: str
    history: list[dict[str, str]]
    route: Route
    route_confidence: float
    citations: list[Citation]
    tool: ToolObservation
    prompt_messages: list[dict[str, str]]
    draft: str
    guard_flags: list[str]
    blocked: bool
    error: str | None
