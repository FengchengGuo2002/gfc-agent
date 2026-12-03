"""单轮 token 预算：超限立刻失败，避免一次对话烧掉整月额度。"""

from __future__ import annotations

from dataclasses import dataclass

from gfc_agent.errors import AppError, ErrorCode


class BudgetExceeded(AppError):
    """本轮 token 预算耗尽。"""

    def __init__(self, used: int, limit: int) -> None:
        super().__init__(
            ErrorCode.LLM_BUDGET_EXCEEDED,
            f"本轮已用 {used} token，超过上限 {limit}",
        )


@dataclass(slots=True)
class Budget:
    """一轮对话建一个，传给该轮所有模型调用。"""

    limit: int
    used: int = 0

    def charge(self, tokens: int) -> None:
        self.used += max(tokens, 0)
        if self.used > self.limit:
            raise BudgetExceeded(self.used, self.limit)

    @property
    def remaining(self) -> int:
        return max(self.limit - self.used, 0)
