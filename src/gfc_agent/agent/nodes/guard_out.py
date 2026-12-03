"""出站护栏：事实引用 → 话术红线 → PII 回显 → 空回答兜底。

顺序遵循设计文档 §7.10，任何一项不过都不下发。
"""

from __future__ import annotations

import re

import structlog

from gfc_agent.agent import prompts
from gfc_agent.agent.deps import NodeDeps
from gfc_agent.agent.state import Citation, TurnState

logger = structlog.get_logger(__name__)

# 文档原正则含「一定」，但「一定要先确认收货」这类正常建议会被误杀，故去掉
_REDLINE = re.compile(r"保证|百分百|100%|绝对|承诺赔付|包退包换|无条件退款")
_PHONE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_ID_CARD = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
_CITE = re.compile(r"\[k(\d+)\]")
_NUMBER = re.compile(r"\d")

_MAX_CHARS = 2000


def _mask_pii(text: str) -> tuple[str, bool]:
    masked = _PHONE.sub(lambda m: m.group(0)[:3] + "****" + m.group(0)[-4:], text)
    masked = _ID_CARD.sub(lambda m: m.group(0)[:6] + "********" + m.group(0)[-4:], masked)
    return masked, masked != text


def _cited_kids(citations: list[Citation]) -> set[int]:
    kids: set[int] = set()
    for item in citations:
        kid = str(item.get("kid", ""))
        if kid.startswith("k") and kid[1:].isdigit():
            kids.add(int(kid[1:]))
    return kids


async def guard_out(state: TurnState, deps: NodeDeps) -> dict[str, object]:
    draft = (state.get("draft") or "").strip()
    flags: list[str] = list(state.get("guard_flags") or [])

    if not draft:
        flags.append("empty_draft")
        return {"draft": prompts.load("fallback"), "blocked": False, "guard_flags": flags}

    # citations: list[dict[str, object]] = list(state.get("citations") or [])
    citations: list[Citation] = list(state.get("citations") or [])
    if citations and state.get("route") == "consult":
        valid = _cited_kids(citations)
        used = {int(n) for n in _CITE.findall(draft)}
        if used - valid:
            # 引用了不存在的编号：先摘掉标记，再按「缺引用」继续判
            flags.append("citation_invalid")
            draft = _CITE.sub("", draft).strip()
            used &= valid
        if not used and _NUMBER.search(draft):
            # 有资料却没标出处，且答案带数字（大概率是事实性断言）→ 降级兜底
            logger.warning("guard_missing_citation")
            flags.append("missing_citation")
            return {"draft": prompts.load("fallback"), "blocked": False, "guard_flags": flags}

    if _REDLINE.search(draft):
        logger.warning("guard_redline_hit")
        flags.append("redline_blocked")
        return {"draft": prompts.load("fallback"), "blocked": True, "guard_flags": flags}

    masked, changed = _mask_pii(draft)
    if changed:
        flags.append("pii_masked")
    if len(masked) > _MAX_CHARS:
        masked = masked[:_MAX_CHARS]
        flags.append("truncated")

    return {"draft": masked, "blocked": False, "guard_flags": flags}
