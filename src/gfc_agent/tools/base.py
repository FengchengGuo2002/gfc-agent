"""工具层的公共类型：规格、结果、执行上下文。

权限三级（文档 §7.5）：
- read：只读，需要核验的程序在 agent/runtime.py 里统一执行；
- write：改数据，P6 起才有，需二次确认；
- danger：危险操作（退款等），Agent 不得直接执行，只建工单。

刻意不 import services：避免 tools → services → agent 的反向依赖。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from gfc_agent.config import Settings
from gfc_agent.services.order_provider import OrderProvider
from gfc_agent.storage.db import Db
from gfc_agent.storage.models import SessionRow

Permission = Literal["read", "write", "danger"]


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    description: str
    permission: Permission
    requires_verification: bool = False
    timeout_s: float = 10.0


@dataclass(frozen=True, slots=True)
class ToolResult:
    ok: bool
    content: str
    error_code: str | None = None
    latency_ms: int = 0


@dataclass(slots=True)
class ToolContext:
    db: Db
    session: SessionRow
    provider: OrderProvider
    settings: Settings
