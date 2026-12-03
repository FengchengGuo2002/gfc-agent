"""模型选择：按 tier 取主模型/便宜模型，并给出失败回退链。"""

from __future__ import annotations

from typing import Literal

from gfc_agent.config import get_settings

Tier = Literal["main", "cheap"]


def model_for(tier: Tier) -> str:
    settings = get_settings()
    return settings.model_cheap if tier == "cheap" else settings.model_main


def candidates(tier: Tier, explicit: str | None = None) -> list[str]:
    """调用顺序：显式指定 > tier 默认 > GFC_MODEL_FALLBACK。"""
    settings = get_settings()
    chain = [explicit or model_for(tier)]
    fallback = settings.model_fallback
    if fallback and fallback not in chain:
        chain.append(fallback)
    return chain
