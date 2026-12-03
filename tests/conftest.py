"""测试公用夹具。"""

import os
from collections.abc import AsyncIterator, Iterator
from typing import cast
from uuid import UUID

import asyncpg
import pytest

from gfc_agent.agent.runtime import Runtime, TurnResult
from gfc_agent.config import get_settings
from gfc_agent.llm.budget import Budget
from gfc_agent.security.identity import phone_hash
from gfc_agent.storage.db import Db, dsn_for_asyncpg, init_connection
from gfc_agent.storage.models import SessionRow
from gfc_agent.storage.repos import sessions


@pytest.fixture(autouse=True)
def _isolated_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """每个测试都从干净配置开始，避免 .env / 环境变量串味。"""
    monkeypatch.setenv("GFC_ENV", "test")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
async def pool() -> AsyncIterator[asyncpg.Pool]:
    """真实数据库连接池；连不上时本地跳过、CI 直接失败。"""
    settings = get_settings()
    try:
        pool = await asyncpg.create_pool(
            dsn=dsn_for_asyncpg(settings.database_url),
            min_size=1,
            max_size=2,
            timeout=3.0,
            init=init_connection,
        )
    except (OSError, asyncpg.PostgresError) as exc:
        if os.environ.get("GFC_REQUIRE_DB") == "1":
            pytest.fail(
                f"数据库不可用（GFC_REQUIRE_DB=1，集成用例不允许跳过）：{exc}",
                pytrace=False,
            )
        pytest.skip(f"本地数据库不可用（先启动 .local\\pgsql）：{exc}")

    try:
        yield pool
    finally:
        await pool.close()


@pytest.fixture
async def session_id(pool: asyncpg.Pool) -> AsyncIterator[UUID]:
    """每个用例一个独立会话，结束后级联删除，库不留垃圾。"""
    row = await sessions.create(pool, channel="web")
    try:
        yield row.id
    finally:
        await pool.execute("DELETE FROM session WHERE id = $1", row.id)


@pytest.fixture
async def db(pool: asyncpg.Pool) -> Db:
    """仓储层收 Db 协议；pool 本身满足（fetchrow/fetch/fetchval/execute）。"""
    return cast(Db, pool)


@pytest.fixture
async def session(pool: asyncpg.Pool, session_id: UUID) -> AsyncIterator[SessionRow]:
    row = await sessions.get(pool, session_id)
    assert row is not None
    yield row


# 订单号, 手机后四位, 状态, 金额(分), 承运商, 运单号, 脱敏地址
_SEED_ORDERS: tuple[tuple[str, str, str, int, str | None, str | None, str], ...] = (
    (
        "SO20261201001",
        "8866",
        "shipped",
        19900,
        "顺丰",
        "SF1234567890",
        "上海市浦东新区****路 88 号",
    ),
    ("SO20261201002", "1357", "paid", 8900, None, None, "北京市朝阳区****街 12 号"),
    (
        "SO20261201003",
        "2468",
        "delivered",
        35900,
        "京东物流",
        "JD9876543210",
        "广州市天河区****道 6 号",
    ),
)

_SEED_SQL = """
INSERT INTO mock_order (
    order_no, phone_hash, status, amount_cents, address_masked, carrier, tracking_no
)
VALUES ($1, $2, $3, $4, $5, $6, $7)
ON CONFLICT (order_no) DO UPDATE
   SET phone_hash     = EXCLUDED.phone_hash,
       status         = EXCLUDED.status,
       amount_cents   = EXCLUDED.amount_cents,
       address_masked = EXCLUDED.address_masked,
       carrier        = EXCLUDED.carrier,
       tracking_no    = EXCLUDED.tracking_no,
       updated_at     = now()
"""


@pytest.fixture
async def seeded_orders(pool: asyncpg.Pool) -> None:
    """让依赖演示订单的用例自给自足，不要求有人先跑 scripts/seed_orders.py。

    幂等：按 order_no upsert，且 hash 用当前 settings 的 secret 重算，
    所以即使外部种子脚本用了别的 secret，跑到这里也会被纠正（TEST-011）。
    """
    settings = get_settings()
    for no, tail, status, cents, carrier, tracking, address in _SEED_ORDERS:
        await pool.execute(
            _SEED_SQL,
            no,
            phone_hash(no, tail, secret=settings.verify_hmac_secret),
            status,
            cents,
            address,
            carrier,
            tracking,
        )


class FakeRuntime:
    """集成测试用：不联网、不花钱，固定返回一句话。"""

    def __init__(self, answer: str = "（测试回答）你好，我是客服助手。") -> None:
        self._answer = answer
        self.calls = 0

    async def run(
        self,
        *,
        session_id: str,
        user_text: str,
        history: list[dict[str, str]],
        budget: Budget,
    ) -> TurnResult:
        self.calls += 1
        return TurnResult(answer=self._answer, route="consult")


@pytest.fixture
def fake_runtime() -> Runtime:
    return FakeRuntime()
