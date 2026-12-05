"""知识检索：查 pgvector，把命中块编号成 k1..kN。

和工具调用一样，检索不应该成为图上的必经之路，应该由路由决定走不走这条边。
"""

from __future__ import annotations

import structlog

from gfc_agent.agent.deps import NodeDeps
from gfc_agent.agent.state import Citation, TurnState
from gfc_agent.rag.retriever import Hit

logger = structlog.get_logger(__name__)


def to_citations(hits: list[Hit]) -> list[Citation]:
    """命中顺序即 kid 顺序：k1 分最高。"""
    return [
        Citation(
            kid=f"k{index}",
            chunk_id=str(hit.chunk_id),
            title=hit.title,
            heading=hit.heading,
            text=hit.content,
            score=round(float(hit.score), 4),
        )
        for index, hit in enumerate(hits, start=1)
    ]


async def retrieve(state: TurnState, deps: NodeDeps) -> dict[str, object]:
    if state.get("route") != "consult":
        return {}
    flags: list[str] = list(state.get("guard_flags") or [])
    if not deps.settings.rag_enabled or deps.retrieve is None:
        return {"citations": []}

    query = (state.get("user_text") or "").strip()
    if not query:
        return {"citations": []}

    try:
        result = await deps.retrieve(query=query)
    except Exception:
        logger.warning("retrieve_failed", exc_info=True)
        flags.append("retrieve_failed")
        return {"citations": [], "guard_flags": flags}

    if result is None:
        flags.append("retrieve_unavailable")
        return {"citations": [], "guard_flags": flags}
    if result.degraded:
        flags.append("retrieve_degraded")

    citations = to_citations(result.hits)
    logger.info("retrieve_done", hits=len(citations), degraded=result.degraded)
    return {"citations": citations, "guard_flags": flags}
