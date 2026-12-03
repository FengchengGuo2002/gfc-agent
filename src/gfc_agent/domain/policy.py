"""业务策略常量：跨模块共享的「规则」，不放数据访问、不调模型。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class HandoffRule:
    code: str
    label: str
    priority: int
    keywords: tuple[str, ...]


# 优先级：1 最高。文档 §7.7 的三档
HANDOFF_RULES: tuple[HandoffRule, ...] = (
    HandoffRule(
        code="complaint",
        label="投诉",
        priority=1,
        keywords=("投诉", "差评", "举报", "太差", "骗", "赔", "曝光", "315"),
    ),
    HandoffRule(
        code="manual",
        label="用户要求人工",
        priority=2,
        keywords=("人工", "客服", "转接", "真人"),
    ),
    HandoffRule(
        code="other",
        label="其他",
        priority=3,
        keywords=(),
    ),
)


def match_rule(text: str) -> HandoffRule:
    """命中最具体的规则；都没命中落到 other（优先级 3）。"""
    lowered = text.lower()
    for rule in HANDOFF_RULES:
        if any(word.lower() in lowered for word in rule.keywords):
            return rule
    return HANDOFF_RULES[-1]
