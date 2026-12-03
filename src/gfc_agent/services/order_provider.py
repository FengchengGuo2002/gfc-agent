"""订单数据源：协议 + mock 实现。

接真实 OMS 时只新增一个实现类，agent/ 与 tools/ 不需要改。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from gfc_agent.storage.db import Db


@dataclass(frozen=True, slots=True)
class Order:
    order_no: str
    status: str
    amount_cents: int
    created_at: datetime
    shipped_at: datetime | None
    delivered_at: datetime | None
    carrier: str | None
    tracking_no: str | None
    address_masked: str | None

    @property
    def amount_yuan(self) -> str:
        return f"{self.amount_cents / 100:.2f}"


class OrderProvider(Protocol):
    async def get_order(self, order_no: str) -> Order | None: ...

    async def get_phone_hash(self, order_no: str) -> str | None:
        """订单绑定的手机尾号哈希；订单不存在返回 None。"""
        ...


_STATUS_TEXT = {
    "paid": "已付款，等待发货",
    "shipped": "已发货",
    "delivered": "已签收",
    "cancelled": "已取消",
}


def status_text(status: str) -> str:
    return _STATUS_TEXT.get(status, status)


class MockOrderProvider:
    """读 mock_order 种子表；订单号精确匹配。"""

    def __init__(self, db: Db) -> None:
        self._db = db

    async def get_order(self, order_no: str) -> Order | None:
        row: Any = await self._db.fetchrow(
            """
            SELECT order_no, status, amount_cents, created_at,
                   shipped_at, delivered_at, carrier, tracking_no, address_masked
              FROM mock_order
             WHERE order_no = $1
            """,
            order_no,
        )
        if row is None:
            return None
        return Order(
            order_no=str(row["order_no"]),
            status=str(row["status"]),
            amount_cents=int(row["amount_cents"]),
            created_at=row["created_at"],
            shipped_at=row["shipped_at"],
            delivered_at=row["delivered_at"],
            carrier=row["carrier"],
            tracking_no=row["tracking_no"],
            address_masked=row["address_masked"],
        )

    async def get_phone_hash(self, order_no: str) -> str | None:
        value = await self._db.fetchval(
            "SELECT phone_hash FROM mock_order WHERE order_no = $1", order_no
        )
        return None if value is None else str(value)


def build_order_provider(db: Db, provider: str = "mock") -> OrderProvider:
    if provider != "mock":
        raise ValueError(f"暂不支持的订单数据源：{provider}")
    return MockOrderProvider(db)
